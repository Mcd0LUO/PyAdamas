# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr.py —— R39 从 selfhost/lower.py 拆出的第 2/3 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：lower_base.py → lower_expr.py → lower_stmt.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：类预扫描 + 类型辅助（const/容器/注解/切片）+ 表达式降级：expr_type / gen_expr / 二元/比较/boolop/调用/方法/IO/类实例化。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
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
            unsup("class inheritance")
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
        if cls_node_used_list(body, ci.name) == 0:
            unsup("class " + ci.name + " is never constructed (need_class_obj 未建模)")
        CLASSES.append(ci)
        i += 1
    # R38 G21：隐式字段补齐（显式字段/方法签名已就绪，按 stage0 定型序布局）。
    ext: list[str] = []
    imp_collect_ext(body, ext)
    i = 0
    while i < len(CLASSES):
        imp_scan_class(CLASSES[i], ext)
        i += 1
    # R39 G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再按 stage0 定型序定稿布局。
    imp_infer_holes(body, ext)
    i = 0
    while i < len(CLASSES):
        imp_layout_class(CLASSES[i])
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
    return 0


def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    # dict 字面量的静态类型：空 dict 取期望类型（注解），非空按首元素推断。
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    if len(ks) == 0:
        if m.expect[0:5] == "dict[":
            return m.expect
        unsup("empty dict without annotation")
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
            if lt == "big" or rt == "big":
                if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
                        unsup("bitwise op on float")
                    return "big"
                return arith_ty(lt, rt, op)
            if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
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
            bt: str = expr_type(m, env, n.kids[0])
            if is_slice_node(n.kids[1]) == 1:
                # str 切片返回 str；list 切片返回同类型 list（stage0 对
                # List 类型发 pa_list_slice，返回类型就是容器基因类型）。
                if bt == IR_STR:
                    return IR_STR
                if ty_is_list_ty(bt) == 1:
                    return bt
                unsup("slice of " + bt)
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
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    return "list[str]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                unsup("sys." + attr)
            if is_time_mod(n.kids[0]) == 1:
                unsup("time." + attr)
            bt2: str = expr_type(m, env, n.kids[0])
            ci2: int = cls_find(bt2)
            if ci2 < 0:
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
            ci0: int = cls_find(bty0)
            if ci0 >= 0:
                mi0: int = cls_method_find(CLASSES[ci0], attr0)
                if mi0 < 0:
                    unsup("class method ." + attr0)
                return CLASSES[ci0].method_rets[mi0]
            return method_ret_ty(m, env, attr0, expr_type(m, env, fn0.kids[0]))
        if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
            cnm: str = head_args(fn0.head)
            if cls_find(cnm) >= 0:
                return cnm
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
                unsup("list(" + lt0 + ")")
            fi: int = fn_find(m, cnm)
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
    # stage0 lower_expr 入口：表达式节点行号 > 0 时改写 cur_line（单行语句里
    # 等于语句行；f-string 内嵌表达式由 gen_joined 临时设成 1）。
    if m.expr_line > 0:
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
                return e_const_str_ty(m, f, intern_str(m, decode_bytes_inner(inner[2:len(inner) - 1])), "bytes")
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
            ci3: int = cls_find(bt3)
            if ci3 < 0:
                unsup("attribute on " + bt3)
            fi3: int = cls_field_find(CLASSES[ci3], attr)
            if fi3 < 0:
                unsup("attribute ." + attr + " is not a field")
            base3: int = gen_expr(m, f, env, n.kids[0])
            return e_field_get(m, f, base3, 8 * (1 + fi3), CLASSES[ci3].field_tys[fi3])
        if h[0:8] == "UnaryOp(":
            op: str = head_args(h)
            if op == "-":
                ot0: str = expr_type(m, env, n.kids[0])
                if ot0 == "big":
                    vb: int = gen_expr(m, f, env, n.kids[0])
                    rb: int = e_call_rt(m, f, "pa_big_neg", "big", [vb])
                    rc_temp_push(m, f, rb)
                    return rb
                v: int = gen_expr(m, f, env, n.kids[0])
                if ot0 == IR_FLOAT:
                    return e_un_neg(m, f, v, IR_FLOAT)
                return e_un_neg(m, f, v, IR_INT)
            if op == "~":
                ot2: str = expr_type(m, env, n.kids[0])
                if ot2 == "big":
                    v2b: int = gen_expr(m, f, env, n.kids[0])
                    r2b: int = e_call_rt(m, f, "pa_big_not", "big", [v2b])
                    rc_temp_push(m, f, r2b)
                    return r2b
                v2: int = gen_expr(m, f, env, n.kids[0])
                if ot2 != IR_INT and ot2 != IR_BOOL:
                    unsup("unary ~ on non-int")
                return e_un_bitnot(m, f, v2)
            if op == "not":
                ot3: str = expr_type(m, env, n.kids[0])
                v3: int = gen_expr(m, f, env, n.kids[0])
                if ot3 == "big":
                    # stage0 truth_bool(big) → pa_big_truth 再接 un.not。
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                if ot3 != IR_INT and ot3 != IR_BOOL:
                    unsup("unary not on " + ot3)
                return e_un_not(m, f, v3)
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            return gen_boolop(m, f, env, n)
        unsup("expr bin " + h)
    if k == "CMP":
        return gen_compare(m, f, env, n)
    if k == "CALL":
        return gen_call(m, f, env, n)
    if k == "SEQ" and n.head == "List":
        et: str = list_elem_ty(m, env, n)
        if len(n.kids) == 0 and m.expect[0:5] == "list[":
            et = m.expect[5:len(m.expect) - 1]
        vals: list[int] = []
        fresh_vals: list[int] = []
        i4: int = 0
        while i4 < len(n.kids):
            ety4: str = expr_type(m, env, n.kids[i4])
            ev: int = gen_expr(m, f, env, n.kids[i4])
            ev = coerce(m, f, ev, ety4, et)
            if is_heap(et):
                # stage0 lower_list_like：fresh 元素先记下，容器构造完再 take
                # （直接 rc_temp_take，不调整 rc_pushes —— 语句水位保留）。
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                else:
                    rc_inc(m, f, ev)
            vals.append(ev)
            i4 += 1
        v: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, v)
        i4 = 0
        while i4 < len(fresh_vals):
            rc_temp_take(m, f, fresh_vals[i4])
            i4 += 1
        return v
    if k == "SEQ" and n.head == "Tuple":
        # R37：tuple 字面量（元素先逐个求值；堆元素 retain，整体进临时栈）。
        if len(n.kids) == 0:
            unsup("empty tuple literal")
        tt: str = expr_type(m, env, n)
        ets3: list[str] = tuple_elem_tys(tt)
        tvals: list[int] = []
        tfresh: list[int] = []
        i6: int = 0
        while i6 < len(n.kids):
            ety6: str = expr_type(m, env, n.kids[i6])
            ev6: int = gen_expr(m, f, env, n.kids[i6])
            ev6 = coerce(m, f, ev6, ety6, ets3[i6])
            if is_heap(ets3[i6]):
                if fresh_take(f, ev6) == 1:
                    tfresh.append(ev6)
                else:
                    rc_inc(m, f, ev6)
            tvals.append(ev6)
            i6 += 1
        tv: int = e_tuple_new(m, f, tvals, tt)
        rc_temp_push(m, f, tv)
        i6 = 0
        while i6 < len(tfresh):
            rc_temp_take(m, f, tfresh[i6])
            i6 += 1
        return tv
    if k == "SEQ" and n.head == "JoinedStr":
        return gen_joined(m, f, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return gen_ifexp(m, f, env, n)
    if k == "LABELED" and n.head == "Dict":
        return gen_dict_literal(m, f, env, n)
    unsup("expression kind " + k)
    return 0


def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_dict：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)
    # 后逐个 pa_dict_set；堆键/堆值先 retain_elem 一份引用。
    ty: str = expr_type(m, env, n)
    kt: str = dict_key_ty(ty)
    vt: str = dict_val_ty(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(kt))
    vo: int = e_const_int(m, f, own_kind_of(vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    # stage0 lower_dict 用 push_temp（不是 def_heap）：写槽走 retain 而非 take。
    rc_temp_push_borrowed(m, f, d)
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    i: int = 0
    while i < len(ks):
        k: int = gen_expr(m, f, env, ks[i])
        k = coerce(m, f, k, expr_type(m, env, ks[i]), kt)
        if is_heap(kt) == 1:
            retain_elem(m, f, k)
        v: int = gen_expr(m, f, env, vs[i])
        v = coerce(m, f, v, expr_type(m, env, vs[i]), vt)
        if is_heap(vt) == 1:
            retain_elem(m, f, v)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
        i += 1
    return d


def big_bin_rt(op: str) -> str:
    if op == "+":
        return "pa_big_add"
    if op == "-":
        return "pa_big_sub"
    if op == "*":
        return "pa_big_mul"
    if op == "//":
        return "pa_big_floordiv"
    if op == "%":
        return "pa_big_mod"
    if op == "**":
        return "pa_big_pow"
    if op == "&":
        return "pa_big_and"
    if op == "|":
        return "pa_big_or"
    if op == "^":
        return "pa_big_xor"
    if op == "<<":
        return "pa_big_lshift"
    if op == ">>":
        return "pa_big_rshift"
    if op == "/":
        return "pa_big_truediv"
    unsup("big binary op " + op)
    return ""


def gen_big_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                  lt: str, rt: str) -> int:
    # stage0 lower_big_binary：两侧先求值，再按 AST 类型逐个加宽到 big；
    # 运算全走 pa_big_*（真除 / 是 pa_big_truediv，结果 float）。
    rty: str = arith_ty(lt, rt, op)
    exp: str = m.expect
    m.expect = ""
    at: str = lt
    bt: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) == 1 and lt == "u64":
        at = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) == 1 and rt == "u64":
        bt = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    fn: str = big_bin_rt(op)
    a = coerce(m, f, a, at, "big")
    b = coerce(m, f, b, bt, "big")
    if rty == IR_FLOAT:
        return e_call_rt(m, f, fn, IR_FLOAT, [a, b])
    r: int = e_call_rt(m, f, fn, "big", [a, b])
    rc_temp_push(m, f, r)
    return r


def gen_binop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    op: str = head_args(n.head)
    kind: str = ""
    if op == "+":
        kind = "add"
    elif op == "-":
        kind = "sub"
    elif op == "*":
        kind = "mul"
    elif op == "/":
        kind = "div"
    elif op == "//":
        kind = "floordiv"
    elif op == "%":
        kind = "mod"
    elif op == "**":
        kind = "pow"
    elif op == "&":
        kind = "and"
    elif op == "|":
        kind = "or"
    elif op == "^":
        kind = "xor"
    elif op == "<<":
        kind = "shl"
    elif op == ">>":
        kind = "shr"
    else:
        unsup("binary op " + op + " (IR 形态超出 asm.py 子集)")
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = gen_expr(m, f, env, n.kids[0])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if lt == "big" or rt == "big":
        return gen_big_binop(m, f, env, n, op, lt, rt)
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = arith_ty(lt, rt, op)
    # stage0：两侧先求值，再按 AST 类型逐个 coerce 到结果类型（-O0 口径）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, rty)
    b = coerce(m, f, b, rt, rty)
    return e_bin_ty(m, f, kind, rty, a, b)


def gen_big_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str,
                    lt: str, rt: str) -> int:
    # stage0 compare_ops：big/big、big/int 走 pa_big_cmp；big/float 用精确
    # 混比 pa_big_cmp_f64（NaN=-2，序比较再与「!= -2」取 and）。
    exp: str = m.expect
    m.expect = ""
    ct_a: str = lt
    ct_b: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) == 1 and lt == "u64":
        ct_a = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) == 1 and rt == "u64":
        ct_b = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    if lt == IR_FLOAT or rt == IR_FLOAT:
        lb: int = 0
        if lt == "big":
            lb = 1
        bv: int = -1
        fv: int = -1
        if lb == 1:
            bv = a
            fv = b
        else:
            bv = b
            fv = a
        cv: int = e_call_rt(m, f, "pa_big_cmp_f64", IR_INT, [bv, fv])
        zero: int = e_const_int(m, f, 0)
        if kind == "eq" or kind == "ne":
            return e_cmp(m, f, kind, cv, zero)
        ordk: str = kind
        if lb == 0:
            if kind == "lt":
                ordk = "gt"
            elif kind == "le":
                ordk = "ge"
            elif kind == "gt":
                ordk = "lt"
            elif kind == "ge":
                ordk = "le"
        c1: int = e_cmp(m, f, ordk, cv, zero)
        neg2: int = e_const_int(m, f, -2)
        c2: int = e_cmp(m, f, "ne", cv, neg2)
        return e_bin_ty(m, f, "and", IR_BOOL, c1, c2)
    a = coerce(m, f, a, ct_a, "big")
    b = coerce(m, f, b, ct_b, "big")
    cv2: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [a, b])
    return e_cmp(m, f, kind, cv2, e_const_int(m, f, 0))


def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) != 1 or len(n.kids) != 2:
        unsup("chained comparison")
    op: str = n.labels[0]
    kind: str = ""
    if op == "<":
        kind = "lt"
    elif op == "<=":
        kind = "le"
    elif op == ">":
        kind = "gt"
    elif op == ">=":
        kind = "ge"
    elif op == "==":
        kind = "eq"
    elif op == "!=":
        kind = "ne"
    elif op == "in" or op == "not in":
        return gen_contains(m, f, env, n, op)
    else:
        unsup("comparison op " + op)
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # R37 G12：str 比较（==/!=/< /<=/>/>=）在 IR 里仍是 cmp.*（操作数是 str），
    # 内容比较由后端（pa_str_eq / pa_str_cmp）完成；这里只放行类型。
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = gen_expr(m, f, env, n.kids[0])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
        cty = IR_FLOAT
    if lt == "u64" or rt == "u64":
        if lt != "u64" or rt != "u64":
            unsup("mixed u64/int comparison")
        cty = "u64"
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, cty)
    b = coerce(m, f, b, rt, cty)
    return e_cmp(m, f, kind, a, b)


def dict_key_ty(ty: str) -> str:
    # "dict[str, int]" -> "str"（key 类型）；非 dict 返回空串。
    if ty[0:5] != "dict[":
        return ""
    cpos: int = ty.find(",")
    if cpos < 0:
        return ""
    return ty[5:cpos]


def list_elem_ty_of(ty: str) -> str:
    # "list[int]" -> "int"；非 list 返回空串。
    if ty[0:5] != "list[":
        return ""
    return ty[5:len(ty) - 1]


def gen_contains(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # stage0 lower Compare(In/NotIn)：先求左值再求右值，容器是右操作数。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[0])
    r: int = gen_expr(m, f, env, n.kids[1])
    flag: int = -1
    kty: str = dict_key_ty(rt)
    ety: str = list_elem_ty_of(rt)
    if kty != "":
        v = coerce(m, f, v, lt, kty)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ety != "":
        v = coerce(m, f, v, lt, ety)
        if ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        else:
            unsup("in list[" + ety + "]")
    elif rt == IR_STR:
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    else:
        unsup("in " + rt)
    if op == "not in":
        flag = e_un_not(m, f, flag)
    return flag


def truth_val(m: IrMod, f: IrFn, env: Env, v: int, ty: str) -> int:
    # int/bool 的真值就是值本身（stage0 truth_bool 对这两类不加 IR）。
    if ty == IR_INT or ty == IR_BOOL:
        return v
    # float 真值：stage0 直接把 float vreg 交给 branch（0.0 假 / NaN 真由后端判）。
    if ty == IR_FLOAT:
        return v
    # str 真值：stage0 truth_bool 对 str 不加 IR，branch 直接吃 str vreg；
    # 后端对堆类型发 `cmpq $0, (%rax)`（测 +0 的 len），空串为假。
    if ty == IR_STR:
        return v
    if ty == "big":
        # stage0 truth_bool：big → pa_big_truth（零为假）。
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    unsup("truth value of " + ty)
    return v


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    ty: str = expr_type(m, env, n)
    if ty != IR_INT and ty != IR_BOOL and ty != IR_STR and ty != IR_FLOAT:
        unsup("boolop on " + ty)
    op: str = head_args(n.head)
    is_and: int = 0
    if op == "and":
        is_and = 1
    elif op == "or":
        is_and = 0
    else:
        unsup("boolop " + op)
    # stage0 lower_boolop：结果 join 类型是 int/bool 时只需 1 个槽（判真与结果同槽）；
    # 其余（str/float）需要 2 个 borrow 槽——tmp 存操作数原值（判真用），tmp_out
    # 存结果值。两个槽都是 new_borrow_slot：退栈不释放、帧记录不登记 owned。
    two_slots: int = 1
    if ty == IR_INT or ty == IR_BOOL:
        two_slots = 0
    tmp: int = fn_slot_new(f, ty)
    if two_slots == 1:
        f.borrow_slots.append(tmp)
    tmp_out: int = tmp
    if two_slots == 1:
        tmp_out = fn_slot_new(f, ty)
        f.borrow_slots.append(tmp_out)
    tag: str = "and"
    if is_and == 0:
        tag = "or"
    end: int = fn_new_block(f, tag + ".end")
    acc_ty: str = expr_type(m, env, n.kids[0])
    acc: int = gen_expr(m, f, env, n.kids[0])
    e_store_slot(m, f, tmp, acc)
    if two_slots == 1:
        # float join 时结果槽存 coerce 到 join 类型的值；同类型 str/float 无 op。
        if ty == IR_FLOAT and acc_ty == IR_INT:
            unsup("boolop int|float join (unknown 槽/装箱未建模)")
        e_store_slot(m, f, tmp_out, acc)
    i: int = 1
    while i < len(n.kids):
        load_ty: str = acc_ty
        if ty == IR_FLOAT:
            load_ty = ty
        cur: int = e_load_slot(m, f, tmp, load_ty)
        rhs: int = fn_new_block(f, tag + ".rhs")
        nxt: int = end
        if i + 1 < len(n.kids):
            nxt = fn_new_block(f, tag + ".next")
        bv: int = truth_val(m, f, env, cur, load_ty)
        if is_and == 1:
            e_branch(m, f, bv, rhs, nxt)
        else:
            e_branch(m, f, bv, nxt, rhs)
        fn_switch(f, rhs)
        v: int = gen_expr(m, f, env, n.kids[i])
        acc_ty = expr_type(m, env, n.kids[i])
        e_store_slot(m, f, tmp, v)
        if two_slots == 1:
            if ty == IR_FLOAT and acc_ty == IR_INT:
                unsup("boolop int|float join (unknown 槽/装箱未建模)")
            e_store_slot(m, f, tmp_out, v)
        e_jump(m, f, nxt)
        if nxt == end:
            i += 1
            break
        fn_switch(f, nxt)
        i += 1
    fn_switch(f, end)
    return e_load_slot(m, f, tmp_out, ty)


def ifexp_join(tb: str, to: str) -> str:
    if tb == to:
        return tb
    if (tb == IR_INT or tb == IR_BOOL) and (to == IR_INT or to == IR_BOOL):
        return IR_INT
    if tb == IR_FLOAT or to == IR_FLOAT:
        if tb == IR_BOOL or to == IR_BOOL:
            unsup("ifexp bool/float mix")
        return IR_FLOAT
    unsup("ifexp branch types " + tb + " / " + to)
    return IR_INT


def ifexp_coerce(m: IrMod, f: IrFn, env: Env, n: Node, v: int, want: str) -> int:
    t: str = expr_type(m, env, n)
    if t == want:
        return v
    # bool 是 int 的子类型：stage0 的 coerce(bool→int) 在 -O0 IR 里是空操作。
    if t == IR_BOOL and want == IR_INT:
        return v
    if t == IR_INT and want == IR_FLOAT:
        return fn_def(m, f, IR_FLOAT, "convert " + vs(v))
    unsup("ifexp branch coerce " + t + " -> " + want)
    return v


def gen_ifexp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_container.cpp lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名与 stage0 完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    # R42：ifexp 的 join 槽是 new_borrow_slot（借用槽），不是 owned 局部槽。
    # 必须登记到 f.borrow_slots，否则 release_heap_slots 会在函数出口对**借用值**
    # 再发一次 load/dec -> 双重释放（stage2 自举时 SIGSEGV/refcount panic：
    # 源码里 `x if cond else y` 的堆结果就是这个形态）。stage0 出口对借用槽
    # 一条指令都不发（连 load/dec/清零都没有），这里与 stage0 对齐。
    f.borrow_slots.append(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce(m, f, env, body, bv, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce(m, f, env, orelse, ov, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    unsup("f-string format of " + ty)
    return ""


def gen_joined(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_convert.cpp lower_joined（f-string）：先发空串 seed →
    # 逐段 piece（常量 const.str；FormattedValue 走 pa_fmt_*）→ 段间
    # pa_str_concat。行号口径：内嵌表达式在 f-string 子解析器里从 1 起，
    # stage0 的 cur_line 被改写后**不恢复**（后续指令沿用，直到下个语句/目标
    # 复位）。
    return gen_joined_parts(m, f, env, n)


def gen_joined_parts(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    acc: int = e_const_str(m, f, intern_str(m, ""))
    first: int = 1
    i: int = 0
    while i < len(n.kids):
        part: Node = n.kids[i]
        piece: int = -1
        if part.kind == "LEAF" and part.head[0:9] == "Constant(":
            inner: str = const_inner(part.head)
            if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
                unsup("non-string literal in f-string")
            txt: str = decode_str_inner(inner[1:len(inner) - 1])
            if len(txt) > 0:
                piece = e_const_str(m, f, intern_str(m, txt))
        elif part.kind == "FMT":
            ch: str = head_args(part.head)
            eq: int = ch.find("=")
            if eq < 0:
                unsup("f-string conversion shape")
            conv: int = int(ch[eq + 1:])
            if conv != -1:
                unsup("f-string conversion")
            val: Node = grp(part, "value:")[0]
            vty: str = expr_type(m, env, val)
            fn: str = fmt_fn_for(vty)
            prev: int = m.expr_line
            m.expr_line = 1
            m.cur_line = 1
            rawv: int = gen_expr(m, f, env, val)
            # stage0：spec 先默认 const.str("")，有格式说明时再按 JoinedStr
            # 递归 lower（空串 seed 也要发；常量序号/指令序逐字节复刻）。
            spec: int = e_const_str(m, f, intern_str(m, ""))
            fsv: list[Node] = maybe_grp(part, "format_spec:")
            if len(fsv) > 0:
                spec = gen_joined_parts(m, f, env, fsv[0])
            piece = e_call_rt(m, f, fn, IR_STR, [rawv, spec])
            rc_temp_push(m, f, piece)
            m.expr_line = prev
        else:
            unsup("f-string part")
        if first == 1:
            acc = piece
            first = 0
        else:
            acc = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, piece])
            rc_temp_push_borrowed(m, f, acc)
        i += 1
    return acc


def gen_print(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.groups) > 1:
        i2: int = 1
        while i2 < len(n.groups):
            if n.groups[i2].label[0:8] == "keyword " and n.groups[i2].label != "args:":
                unsup("print keyword argument")
            i2 += 1
    e_call_rt_void(m, f, "pa_print_lock", [])
    first: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, first, e_const_int(m, f, 1))
    args: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(args):
        need: int = fn_new_block(f, "print.sep")
        done: int = fn_new_block(f, "print.item")
        flag: int = e_load_slot(m, f, first, IR_INT)
        e_branch(m, f, flag, done, need)
        fn_switch(f, need)
        e_call_rt_void(m, f, "pa_print_sep", [])
        e_jump(m, f, done)
        fn_switch(f, done)
        v: int = gen_expr(m, f, env, args[i])
        aty: str = expr_type(m, env, args[i])
        if aty == IR_STR:
            e_call_rt_void(m, f, "pa_print_str", [v])
        elif aty == IR_INT:
            e_call_rt_void(m, f, "pa_print_i64", [v])
        elif aty == IR_BOOL:
            e_call_rt_void(m, f, "pa_print_bool", [v])
        elif aty == IR_FLOAT:
            e_call_rt_void(m, f, "pa_print_f64", [v])
        elif aty == "u64":
            e_call_rt_void(m, f, "pa_print_u64", [v])
        elif aty == "big":
            # stage0 print_value：big → pa_big_str + push_temp + print_str。
            bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
            rc_temp_push(m, f, bs)
            e_call_rt_void(m, f, "pa_print_str", [bs])
        else:
            unsup("print(" + aty + ")")
        e_store_slot(m, f, first, e_const_int(m, f, 0))
        i += 1
    e_call_rt_void(m, f, "pa_print_end", [])
    e_call_rt_void(m, f, "pa_print_unlock", [])
    return e_const_none(m, f)


# ── str/int 方法调用（复刻 stage0 lower/method/method_str.cpp 的 -O0 IR）───
# pa_str_method(recv, op, a0, a1, a2)：操作码见 src/ir/ops.h 的 StrOp（序号必须
# 与 runtime/rt_obj.c 一致）。这里只覆盖「静态返回标量/str、无关键字实参」的方法。
def method_attr_name(fn0: Node) -> str:
    h: str = fn0.head
    return h[11:len(h) - 1]


def method_ret_ty(m: IrMod, env: Env, attr: str, rty: str) -> str:
    if rty == IR_STR:
        if attr == "isascii" or attr == "isdigit" or attr == "isalpha" or attr == "isspace":
            return IR_BOOL
        if attr == "isupper" or attr == "islower" or attr == "isalnum":
            return IR_BOOL
        if attr == "startswith" or attr == "endswith":
            return IR_BOOL
        if attr == "find" or attr == "rfind" or attr == "count":
            return IR_INT
        if attr == "upper" or attr == "lower" or attr == "casefold" or attr == "capitalize":
            return IR_STR
        if attr == "title" or attr == "swapcase":
            return IR_STR
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            return IR_STR
        if attr == "expandtabs" or attr == "zfill":
            return IR_STR
        if attr == "replace" or attr == "removeprefix" or attr == "removesuffix":
            return IR_STR
        if attr == "ljust" or attr == "rjust" or attr == "center":
            return IR_STR
        if attr == "join":
            return IR_STR
        # R40 L4：str.split 返回 list[str]（RC 堆对象，元素 str）。
        if attr == "split":
            return "list[str]"
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            return IR_INT
    # R37 G14：list.pop / list.insert。
    if container_elem_ty(rty) != "":
        if attr == "pop":
            return container_elem_ty(rty)
        if attr == "insert":
            return IR_NONE
    unsup("method call ." + attr)
    return IR_INT


def m_arg_str(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int, attr: str) -> int:
    if i >= len(args):
        unsup("method ." + attr + " missing str argument")
    if expr_type(m, env, args[i]) != IR_STR:
        unsup("method ." + attr + " str argument type")
    return gen_expr(m, f, env, args[i])


def m_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
              dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("method ." + attr + " int argument type")
    return gen_expr(m, f, env, args[i])


def m_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("method ." + attr + " arity")


def emit_str_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                    a0: int, a1: int, a2: int) -> int:
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_str_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(ret):
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("method keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = expr_type(m, env, fn0.kids[0])
    if rty == IR_STR:
        ret: str = method_ret_ty(m, env, attr, rty)
        # 无参方法：stage0 在 emit_op 内先造 op 常量、再补 3 个 0 实参。
        op: int = -1
        if attr == "isascii":
            op = 34
        elif attr == "isdigit":
            op = 23
        elif attr == "isalpha":
            op = 24
        elif attr == "isspace":
            op = 25
        elif attr == "isupper":
            op = 26
        elif attr == "islower":
            op = 27
        elif attr == "isalnum":
            op = 28
        elif attr == "upper":
            op = 0
        elif attr == "lower" or attr == "casefold":
            op = 1
        elif attr == "capitalize":
            op = 21
        elif attr == "title":
            op = 22
        elif attr == "swapcase":
            op = 36
        if op >= 0:
            m_arity(attr, args, 0, 0)
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recv0, op, ret, -1, -1, -1)
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            m_arity(attr, args, 0, 1)
            base: int = 2
            if attr == "lstrip":
                base = 3
            elif attr == "rstrip":
                base = 4
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recv1, base, ret, -1, -1, -1)
            chars: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv1, base + 3, ret, chars, -1, -1)
        if attr == "expandtabs":
            m_arity(attr, args, 0, 1)
            recv2: int = gen_expr(m, f, env, fn0.kids[0])
            tabsz: int = m_arg_int(m, f, env, args, 0, 8, attr)
            return emit_str_method(m, f, recv2, 37, ret, tabsz, -1, -1)
        if attr == "zfill":
            m_arity(attr, args, 1, 1)
            recv3: int = gen_expr(m, f, env, fn0.kids[0])
            width: int = m_arg_int(m, f, env, args, 0, 0, attr)
            return emit_str_method(m, f, recv3, 17, ret, width, -1, -1)
        if attr == "removeprefix" or attr == "removesuffix":
            m_arity(attr, args, 1, 1)
            op2: int = 29
            if attr == "removesuffix":
                op2 = 30
            recv4: int = gen_expr(m, f, env, fn0.kids[0])
            aff: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv4, op2, ret, aff, -1, -1)
        if attr == "find" or attr == "rfind":
            m_arity(attr, args, 1, 3)
            op3: int = 12
            if attr == "rfind":
                op3 = 13
            recv5: int = gen_expr(m, f, env, fn0.kids[0])
            sub: int = m_arg_str(m, f, env, args, 0, attr)
            start: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv5, op3, ret, sub, start, endv)
        if attr == "count":
            m_arity(attr, args, 1, 3)
            recv6: int = gen_expr(m, f, env, fn0.kids[0])
            sub2: int = m_arg_str(m, f, env, args, 0, attr)
            start2: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv2: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv6, 16, ret, sub2, start2, endv2)
        if attr == "startswith" or attr == "endswith":
            m_arity(attr, args, 1, 1)
            op4: int = 14
            if attr == "endswith":
                op4 = 15
            recv7: int = gen_expr(m, f, env, fn0.kids[0])
            pfx: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv7, op4, ret, pfx, -1, -1)
        if attr == "ljust" or attr == "rjust" or attr == "center":
            m_arity(attr, args, 1, 2)
            op5: int = 18
            if attr == "rjust":
                op5 = 19
            elif attr == "center":
                op5 = 20
            recv8: int = gen_expr(m, f, env, fn0.kids[0])
            w2: int = m_arg_int(m, f, env, args, 0, 0, attr)
            fill: int = -1
            if len(args) == 2:
                fill = m_arg_str(m, f, env, args, 1, attr)
            return emit_str_method(m, f, recv8, op5, ret, w2, fill, -1)
        if attr == "replace":
            m_arity(attr, args, 2, 3)
            recv9: int = gen_expr(m, f, env, fn0.kids[0])
            old: int = m_arg_str(m, f, env, args, 0, attr)
            new: int = m_arg_str(m, f, env, args, 1, attr)
            cnt: int = m_arg_int(m, f, env, args, 2, -1, attr)
            return emit_str_method(m, f, recv9, 11, ret, old, new, cnt)
        if attr == "join":
            # R37 G13：sep.join(list[str]) → pa_str_method(sep, op=10, list)。
            m_arity(attr, args, 1, 1)
            aty_j: str = expr_type(m, env, args[0])
            if aty_j != "list[str]":
                unsup("join argument type " + aty_j)
            recvj: int = gen_expr(m, f, env, fn0.kids[0])
            listj: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvj, 10, ret, listj, -1, -1)
        if attr == "split":
            # R40 L4：str.split —— 返回 list[str]（RC 堆对象）。
            # stage0 -O0 IR 口径（常量创建顺序 = 参数求值顺序，op 常量在 emit_op
            # 内、晚于 a0/a1）：
            #   split()          → SplitWs=8,   a0/a1/a2 = 0
            #   split(sep[, n])  → SplitSep=9,  a0=sep, a1=maxsplit（默认 -1）
            #   split(None[, n]) → SplitWsMax=40, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvs: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recvs, 8, ret, -1, -1, -1)
            t_sp: str = expr_type(m, env, args[0])
            if t_sp == IR_NONE:
                mxs: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvs, 40, ret, mxs, -1, -1)
            seps: int = m_arg_str(m, f, env, args, 0, attr)
            mxs2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvs, 9, ret, seps, mxs2, -1)
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
    # R37 G14：list.pop([idx]) / list.insert(idx, value)。pop 先取元素（借用），
    # 堆元素补 rc_inc + 登记临时栈（del 会释放容器那份引用），再删；insert 对
    # 堆值先 retain 再带元素种类调 pa_list_insert。
    ety14: str = container_elem_ty(rty)
    if ety14 != "":
        if attr == "pop":
            m_arity(attr, args, 0, 1)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            idx11: int = -1
            if len(args) == 0:
                lv11: int = e_len(m, f, recv11)
                one11: int = e_const_int(m, f, 1)
                idx11 = e_bin(m, f, "sub", lv11, one11)
            else:
                it11: str = expr_type(m, env, args[0])
                idx11 = gen_expr(m, f, env, args[0])
                idx11 = coerce(m, f, idx11, it11, IR_INT)
            ev11: int = e_index_get(m, f, recv11, idx11, ety14)
            if is_heap(ety14) == 1:
                rc_inc(m, f, ev11)
                e_call_rt_void(m, f, "pa_rc_temp", [ev11])
                f.rc_pushes += 1
            e_call_rt_void(m, f, "pa_list_del_index", [recv11, idx11])
            return ev11
        if attr == "insert":
            m_arity(attr, args, 2, 2)
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            it12: str = expr_type(m, env, args[0])
            idx12: int = gen_expr(m, f, env, args[0])
            idx12 = coerce(m, f, idx12, it12, IR_INT)
            vt12: str = expr_type(m, env, args[1])
            exp12: str = m.expect
            m.expect = ety14
            vv12: int = gen_expr(m, f, env, args[1])
            m.expect = exp12
            vv12 = coerce(m, f, vv12, vt12, ety14)
            if is_heap(ety14) == 1:
                retain_elem(m, f, vv12)
            kd12: int = e_const_int(m, f, own_kind_of(ety14))
            e_call_rt_void(m, f, "pa_list_insert", [recv12, idx12, vv12, kd12])
            return e_const_none(m, f)
    unsup("method call ." + attr)
    return 0


def call_has_keywords(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            return 1
        ig += 1
    return 0


def gen_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    if call_has_keywords(n) == 1:
        unsup("constructor keyword argument")
    obj: int = e_obj_new(m, f, ci)  # stage0：先 obj.new，再求实参
    if ci.init_slot >= 0:
        mi: int = cls_method_find(ci, "__init__")
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != len(ci.init_ptys):
            unsup("constructor argument count mismatch: " + ci.name)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(args):
            # R39：构造实参里的空 list 字面量按 __init__ 形参类型定型。
            expw4: str = m.expect
            m.expect = ci.init_ptys[i]
            aty: str = ""
            av4: int = -1
            if ci.init_ptys[i] == "big":
                aty = "big"
                av4 = gen_big_value(m, f, env, args[i])
            else:
                aty = expr_type(m, env, args[i])
                av4 = gen_expr(m, f, env, args[i])
            m.expect = expw4
            if aty != ci.init_ptys[i]:
                if not (aty == IR_BOOL and ci.init_ptys[i] == IR_INT):
                    unsup("constructor argument type mismatch: " + ci.name)
            argv.append(av4)
            i += 1
        if ci.init_fidx >= 0:
            e_call_direct(m, f, ci.init_fidx, ci.method_rets[mi], argv)
        else:
            e_vcall(m, f, ci.init_slot, ci.method_rets[mi], argv)
    return obj


def gen_cls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: Cls, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("class method keyword argument")
    mi: int = cls_method_find(ci, attr)
    if mi < 0:
        unsup("class " + ci.name + " has no method " + attr)
    want: list[str] = ci.method_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(want) - 1:
        unsup("method argument count mismatch: " + ci.name + "." + attr)
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径，
        # 与 append 的实参期望类型同款）。
        expw: str = m.expect
        m.expect = want[i + 1]
        aty: str = ""
        av: int = -1
        if want[i + 1] == "big":
            aty = "big"
            av = gen_big_value(m, f, env, args[i])
        else:
            aty = expr_type(m, env, args[i])
            av = gen_expr(m, f, env, args[i])
        m.expect = expw
        if aty != want[i + 1]:
            if not (aty == IR_BOOL and want[i + 1] == IR_INT):
                unsup("method argument type mismatch: " + attr)
        argv.append(av)
        i += 1
    rty: str = ci.method_rets[mi]
    if ci.method_fidx[mi] >= 0:
        res: int = e_call_direct(m, f, ci.method_fidx[mi], rty, argv)
    else:
        res = e_vcall(m, f, ci.method_slots[mi], rty, argv)
    if is_heap(rty):
        rc_temp_push(m, f, res)
    return res


def gen_sys_exit(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 import_native.cpp：sys.exit(int) 先把实参 coerce 到 int 再
    # call.rt pa_sys_exit；str 实参走 pa_sys_exit_str；None 实参按实参顺序
    # 求值后等价 exit(0)；无实参等价 exit(0)。返回 const.none。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("sys.exit keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("sys.exit argument count")
    if len(args) == 0:
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    at: str = expr_type(m, env, args[0])
    if at == IR_STR:
        # R38：stage0 coerce(expr, str, str) 是空操作 → 直接 pa_sys_exit_str。
        avs: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit_str", [avs])
        return e_const_none(m, f)
    if at == IR_NONE:
        # stage0：None 字面量无副作用，但仍按实参顺序求值，再 exit(0)。
        gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    if at != IR_INT and at != IR_BOOL:
        unsup("sys.exit(" + at + ")")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, at, IR_INT)
    e_call_rt_void(m, f, "pa_sys_exit", [av])
    return e_const_none(m, f)


def gen_time_perf_counter(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 import_native.cpp：time.perf_counter() 是无参 double 返回的 native
    # 调用（R41 L5 缺口）→ call.rt pa_time_perf_counter()（float，%xmm0 返回）。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("time.perf_counter keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 0:
        unsup("time.perf_counter argument count")
    return e_call_rt(m, f, "pa_time_perf_counter", IR_FLOAT, [])


def gen_file_write(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_misc.cpp：file.write(str) → recv 先求值，再求值实参，
    # call.rt pa_file_write(file, str) -> int（返回值可丢弃）。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("file.write keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("file.write argument count")
    at: str = expr_type(m, env, args[0])
    if at != IR_STR:
        unsup("file.write(" + at + ")")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    av: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_file_write", IR_INT, [recv, av])


def gen_file_read(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0 method_misc.cpp::lower_method_file：接收者先求值；read(size)/
    # readline(size) 的 size 缺省 -1（实参 coerce 到 int）；返回值是新串，
    # 由 call_runtime 进临时栈（push_temp，非 fresh）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    nv: int = 0
    if len(args) == 0:
        nv = e_const_int(m, f, -1)
    else:
        at: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        nv = coerce(m, f, av, at, IR_INT)
    fn: str = "pa_file_read"
    if attr == "readline":
        fn = "pa_file_readline"
    rv: int = e_call_rt(m, f, fn, IR_STR, [recv, nv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def gen_file_close(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0：close/flush 无实参，接收者先求值；call.rt 返回 void，
    # 表达式语句再补一个 const.none（与 f.close() 的 IR 一致）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    fn: str = "pa_file_close"
    if attr == "flush":
        fn = "pa_file_flush"
    e_call_rt_void(m, f, fn, [recv])
    return e_const_none(m, f)


OPEN_PARAMS: list[str] = ["file", "mode", "buffering", "encoding", "errors",
                          "newline", "closefd", "opener"]


def open_param_index(nm: str) -> int:
    i: int = 0
    while i < len(OPEN_PARAMS):
        if OPEN_PARAMS[i] == nm:
            return i
        i += 1
    return -1


def open_newline_const(n: Node) -> int:
    # stage0 builtin_misc.cpp：newline 必须是字面量（None/空串/LF/CR/CRLF）→ 0..4；
    # 其它形态由 typecheck/降级报错。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        unsup("open newline must be a literal")
    inner: str = const_inner(n.head)
    if inner == "None":
        return 0
    if len(inner) < 2:
        unsup("open newline value")
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        unsup("open newline value")
    s: str = decode_str_inner(inner[1:len(inner) - 1])
    if len(s) == 0:
        return 1
    if s == chr(10):
        return 2
    if s == chr(13):
        return 3
    if s == chr(13) + chr(10):
        return 4
    unsup("open newline value")
    return 0


def gen_open(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_misc.cpp::lower_builtin_misc(open)：
    #   1) 位置实参按序求值，然后关键字按出现顺序求值（全部求值，含被丢弃的
    #      newline 值）；
    #   2) mode 缺省 const.int 0（运行期哨兵），buffering 缺省 -1，
    #      closefd 缺省 1（缺失的 const 在 args 之前发射）；
    #   3) in.args = {path, fd=-1, mode, buffering, nl, closefd}；
    #   4) def(t_file) + push_temp；encoding/errors 任一给出时再发
    #      pa_file_config(f, enc|0, err|0)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 8:
        unsup("open argument count")
    bound: list[int] = []
    bty: list[str] = []
    bnode: list[Node] = []
    i: int = 0
    while i < 8:
        bound.append(-1)
        bty.append("")
        bnode.append(Node())
        i += 1
    i = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("open starred argument")
        bound[i] = gen_expr(m, f, env, args[i])
        bty[i] = expr_type(m, env, args[i])
        bnode[i] = args[i]
        i += 1
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword ":
            if lab == "keyword **:":
                unsup("open **kwargs")
            kname: str = lab[8:len(lab) - 1]
            kidx: int = open_param_index(kname)
            if kidx < 0:
                unsup("open unexpected keyword " + kname)
            if bound[kidx] >= 0:
                unsup("open multiple values for " + kname)
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("open keyword shape")
            bound[kidx] = gen_expr(m, f, env, kv[0])
            bty[kidx] = expr_type(m, env, kv[0])
            bnode[kidx] = kv[0]
        ig += 1
    if bound[0] < 0:
        unsup("open missing file argument")
    if bound[7] >= 0:
        unsup("open opener argument")
    if bty[0] != IR_STR:
        unsup("open path type " + bty[0])
    mode: int = 0
    if bound[1] < 0:
        mode = e_const_int(m, f, 0)
    else:
        if bty[1] != IR_STR:
            unsup("open mode type " + bty[1])
        mode = bound[1]
    buffering: int = 0
    if bound[2] < 0:
        buffering = e_const_int(m, f, -1)
    else:
        buffering = coerce(m, f, bound[2], bty[2], IR_INT)
    nl: int = 0
    if bound[5] >= 0:
        nl = open_newline_const(bnode[5])
    closefd: int = 0
    if bound[6] < 0:
        closefd = e_const_int(m, f, 1)
    else:
        closefd = coerce(m, f, bound[6], bty[6], IR_INT)
    fdv: int = e_const_int(m, f, -1)
    nlv: int = e_const_int(m, f, nl)
    v: int = e_call_rt(m, f, "pa_file_open", IR_FILE,
                       [bound[0], fdv, mode, buffering, nlv, closefd])
    rc_temp_push_borrowed(m, f, v)
    if bound[3] >= 0 or bound[4] >= 0:
        encv: int = 0
        if bound[3] < 0:
            encv = e_const_int(m, f, 0)
        else:
            if bty[3] != IR_STR and bty[3] != IR_NONE:
                unsup("open encoding type " + bty[3])
            encv = bound[3]
        errv: int = 0
        if bound[4] < 0:
            errv = e_const_int(m, f, 0)
        else:
            if bty[4] != IR_STR and bty[4] != IR_NONE:
                unsup("open errors type " + bty[4])
            errv = bound[4]
        e_call_rt_void(m, f, "pa_file_config", [v, encv, errv])
    return v


def gen_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("call func shape")
    fn0: Node = fk[0]
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        attr: str = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            if attr == "exit":
                return gen_sys_exit(m, f, env, n)
            unsup("sys." + attr + "()")
        if is_time_mod(fn0.kids[0]) == 1:
            if attr == "perf_counter":
                return gen_time_perf_counter(m, f, env, n)
            unsup("time." + attr + "()")
        bty4: str = expr_type(m, env, fn0.kids[0])
        if bty4 == IR_FILE:
            if attr == "write":
                return gen_file_write(m, f, env, n, fn0)
            if attr == "read" or attr == "readline":
                return gen_file_read(m, f, env, n, fn0, attr)
            if attr == "close" or attr == "flush":
                return gen_file_close(m, f, env, n, fn0, attr)
            unsup("file method ." + attr)
        if bty4 == "bytes" and attr == "decode":
            # stage0：recv 先求值，encoding/errors 实参照常求值后丢弃，
            # pa_bytes_decode 只吃接收者。
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            bargs: list[Node] = maybe_grp(n, "args:")
            ib: int = 0
            while ib < len(bargs):
                gen_expr(m, f, env, bargs[ib])
                ib += 1
            rvb: int = e_call_rt(m, f, "pa_bytes_decode", IR_STR, [recv0])
            rc_temp_push_borrowed(m, f, rvb)
            return rvb
        if bty4 == "bytes":
            unsup("bytes method ." + attr)
        if bty4 == IR_STR and attr == "encode":
            # stage0：recv 先求值，encoding 实参求值后丢弃，pa_str_encode(recv)。
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            eargs: list[Node] = maybe_grp(n, "args:")
            ie: int = 0
            while ie < len(eargs):
                gen_expr(m, f, env, eargs[ie])
                ie += 1
            rve: int = e_call_rt(m, f, "pa_str_encode", "bytes", [recv1])
            rc_temp_push_borrowed(m, f, rve)
            return rve
        ci4: int = cls_find(bty4)
        if ci4 >= 0:
            return gen_cls_method_call(m, f, env, n, fn0, CLASSES[ci4], attr)
        if attr == "append":
            bty2: str = expr_type(m, env, fn0.kids[0])
            et2: str = container_elem_ty(bty2)
            if et2 == "":
                unsup("append on " + bty2)
            base2: int = gen_expr(m, f, env, fn0.kids[0])
            args3: list[Node] = maybe_grp(n, "args:")
            if len(args3) != 1:
                unsup("append argument count")
            # 空容器实参按目标元素类型定型（ds.append({})：期望类型来自
            # list[dict[...]] 的元素域，stage0 从调用点参数类型拿到）。
            exp2: str = m.expect
            m.expect = et2
            av2: int = gen_expr(m, f, env, args3[0])
            at2: str = expr_type(m, env, args3[0])
            m.expect = exp2
            if at2 != et2:
                if not (at2 == IR_BOOL and et2 == IR_INT):
                    unsup("append value type")
            flag2: int = 0
            if is_heap(et2):
                retain_elem(m, f, av2)
                flag2 = 1
            elif et2 == IR_FLOAT:
                # 堆标记 4 = 全 float 容器的 double 元素（与 list.new 同口径）。
                flag2 = 4
            zero2: int = e_const_int(m, f, flag2)
            e_call_rt_void(m, f, "pa_list_append", [base2, av2, zero2])
            return e_const_none(m, f)
        return gen_method_call(m, f, env, n, fn0, attr)
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        unsup("indirect call")
    cnm: str = head_args(fn0.head)
    if cls_find(cnm) >= 0:
        return gen_construct(m, f, env, CLASSES[cls_find(cnm)], n)
    # R38 G8：open(...) 返回 file 对象（stage0 builtin open 的 IR 形态）。
    if cnm == "open":
        return gen_open(m, f, env, n)
    if cnm == "print":
        return gen_print(m, f, env, n)
    if cnm == "len_bytes":
        # R39：len_bytes(str/bytes) → pa_len_bytes（UTF-8 字节数，O(1)）。
        args4b: list[Node] = maybe_grp(n, "args:")
        if len(args4b) != 1:
            unsup("len_bytes argument count")
        lty4: str = expr_type(m, env, args4b[0])
        if lty4 != IR_STR and lty4 != "bytes":
            unsup("len_bytes on " + lty4)
        lv4: int = gen_expr(m, f, env, args4b[0])
        return e_call_rt(m, f, "pa_len_bytes", IR_INT, [lv4])
    if cnm == "len":
        args4: list[Node] = maybe_grp(n, "args:")
        if len(args4) != 1:
            unsup("len argument count")
        lty: str = expr_type(m, env, args4[0])
        if (lty != IR_STR and container_elem_ty(lty) == "" and lty[0:5] != "dict[" and
                lty != "bytes" and ty_is_tuple_ty(lty) == 0):
            unsup("len on " + lty)
        lv: int = gen_expr(m, f, env, args4[0])
        return e_len(m, f, lv)
    if cnm == "int":
        args9: list[Node] = maybe_grp(n, "args:")
        if len(args9) != 1:
            unsup("int argument count")
        at9: str = expr_type(m, env, args9[0])
        if at9 == IR_STR:
            # R39：int(str) → pa_str_to_i64(s, 10)（stage0 builtin_text.cpp）。
            av9s: int = gen_expr(m, f, env, args9[0])
            base9: int = e_const_int(m, f, 10)
            return e_call_rt(m, f, "pa_str_to_i64", IR_INT, [av9s, base9])
        if at9 == "big":
            # stage0 builtin_text.cpp：int(big) 是恒等（big 类型原样返回）。
            return gen_expr(m, f, env, args9[0])
        if at9 != IR_INT and at9 != IR_BOOL and at9 != IR_FLOAT:
            unsup("int() on " + at9)
        av9: int = gen_expr(m, f, env, args9[0])
        if at9 == IR_INT:
            return av9
        return explicit_convert(m, f, av9, at9, IR_INT)
    if cnm == "float":
        args10: list[Node] = maybe_grp(n, "args:")
        if len(args10) != 1:
            unsup("float argument count")
        at10: str = expr_type(m, env, args10[0])
        if at10 == IR_STR:
            # R39：float(str) → pa_str_to_f64(s)（返回值在 %xmm0）。
            av10s: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [av10s])
        if at10 == "big":
            av10b: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [av10b])
        if at10 != IR_INT and at10 != IR_BOOL and at10 != IR_FLOAT:
            # R39 G2：str→float 在 stage0 是 pa_str_to_f64 运行时调用。
            if at10 != IR_STR:
                unsup("float() on " + at10)
            avs10: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [avs10])
        av10: int = gen_expr(m, f, env, args10[0])
        if at10 == IR_FLOAT:
            return av10
        return explicit_convert(m, f, av10, at10, IR_FLOAT)
    if cnm == "cast_u64":
        argsc64: list[Node] = maybe_grp(n, "args:")
        if len(argsc64) != 1:
            unsup("cast_u64 argument count")
        atc64: str = expr_type(m, env, argsc64[0])
        if atc64 != IR_INT and atc64 != IR_BOOL and atc64 != "u64":
            unsup("cast_u64(" + atc64 + ")")
        avc64: int = gen_expr(m, f, env, argsc64[0])
        return explicit_convert(m, f, avc64, atc64, "u64")
    if cnm == "cast_i64":
        # R39 G1：stage0 lower_builtin_call 的 cast_* 一视同仁走 convert_to；
        # 这里补符号版：int/bool/u64/float → int 全部是显式 convert
        # （int→int 无指令，stage0 同）。
        argsi64: list[Node] = maybe_grp(n, "args:")
        if len(argsi64) != 1:
            unsup("cast_i64 argument count")
        ati64: str = expr_type(m, env, argsi64[0])
        if ati64 != IR_INT and ati64 != IR_BOOL and ati64 != "u64" and ati64 != IR_FLOAT:
            unsup("cast_i64(" + ati64 + ")")
        avi64: int = gen_expr(m, f, env, argsi64[0])
        return explicit_convert(m, f, avi64, ati64, IR_INT)
    if cnm == "bytes":
        # stage0 builtin_seq bytes()：list 实参先求值一次（丢弃），再求值一次
        # 交给 pa_bytes_from_list（-O0 IR 里是两条 list.new 序列）。
        argsb: list[Node] = maybe_grp(n, "args:")
        if len(argsb) == 0 or len(argsb) > 2:
            unsup("bytes argument count")
        atb: str = expr_type(m, env, argsb[0])
        if atb == "bytes":
            return gen_expr(m, f, env, argsb[0])
        if atb != "list[int]" and atb != "list[bool]":
            unsup("bytes(" + atb + ")")
        gen_expr(m, f, env, argsb[0])
        itemb: int = gen_expr(m, f, env, argsb[0])
        rvb2: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [itemb])
        rc_temp_push_borrowed(m, f, rvb2)
        return rvb2
    # R39：stage0 builtin list(x)/list()（pa_str_to_list / pa_list_copy /
    # 空表 pa_list_new(0, kind)）；返回值是新堆值，push_temp 口径 = borrowed。
    if cnm == "list":
        argsl: list[Node] = maybe_grp(n, "args:")
        if len(argsl) == 0:
            unsup("list() 空表（stage0 结果类型 list[unknown]）未建模")
        if len(argsl) != 1:
            unsup("list argument count")
        atl: str = expr_type(m, env, argsl[0])
        if atl == IR_STR:
            avl: int = gen_expr(m, f, env, argsl[0])
            rvl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [avl])
            rc_temp_push_borrowed(m, f, rvl)
            return rvl
        if ty_is_list_ty(atl) == 1:
            avl2: int = gen_expr(m, f, env, argsl[0])
            rvl2: int = e_call_rt(m, f, "pa_list_copy", atl, [avl2])
            rc_temp_push_borrowed(m, f, rvl2)
            return rvl2
        unsup("list(" + atl + ")")
    if cnm == "str":
        args11: list[Node] = maybe_grp(n, "args:")
        if len(args11) != 1:
            unsup("str argument count")
        at11: str = expr_type(m, env, args11[0])
        if at11 == IR_EXC:
            # R40：str(异常值) → pa_exc_value_str（stage0 convert_to
            # Exception→Str 的分支）。call.rt 新堆串 + 临时栈（借用口径：
            # 写槽时 stage0 走 rc_inc，不是 take）。
            av11e: int = gen_expr(m, f, env, args11[0])
            r11e: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [av11e])
            rc_temp_push_borrowed(m, f, r11e)
            return r11e
        if at11 == "big":
            # stage0 convert_to Big→Str：pa_big_str（新堆串 + 临时栈）。
            av11b: int = gen_expr(m, f, env, args11[0])
            r11b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [av11b])
            rc_temp_push(m, f, r11b)
            return r11b
        if at11 != IR_STR and at11 != IR_FLOAT and at11 != IR_INT and at11 != IR_BOOL:
            unsup("str() on " + at11)
        av11: int = gen_expr(m, f, env, args11[0])
        if at11 == IR_STR:
            return av11
        r11: int = explicit_convert(m, f, av11, at11, IR_STR)
        rc_temp_push(m, f, r11)
        return r11
    if cnm == "abs":
        args5: list[Node] = maybe_grp(n, "args:")
        if len(args5) != 1:
            unsup("abs argument count")
        at5: str = expr_type(m, env, args5[0])
        av5: int = gen_expr(m, f, env, args5[0])
        if at5 == IR_FLOAT:
            return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
        if at5 != IR_INT and at5 != IR_BOOL:
            unsup("abs on " + at5)
        return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])
    if cnm == "round":
        argsr: list[Node] = maybe_grp(n, "args:")
        if len(argsr) == 0 or len(argsr) > 2:
            unsup("round argument count")
        atr: str = expr_type(m, env, argsr[0])
        if atr != IR_FLOAT:
            unsup("round on " + atr)
        avr: int = gen_expr(m, f, env, argsr[0])
        nr: int = 0
        if len(argsr) == 2:
            nty: str = expr_type(m, env, argsr[1])
            nr = gen_expr(m, f, env, argsr[1])
            nr = coerce(m, f, nr, nty, IR_INT)
        else:
            nr = e_const_int(m, f, 0)
        rvr: int = e_call_rt(m, f, "pa_round_f64", IR_FLOAT, [avr, nr])
        if len(argsr) == 1:
            # round(float) 的结果是 int（stage0：round_f64 → convert int）。
            return explicit_convert(m, f, rvr, IR_FLOAT, IR_INT)
        return rvr
    if cnm == "sum":
        args6: list[Node] = maybe_grp(n, "args:")
        if len(args6) != 1:
            unsup("sum argument count")
        st6: str = expr_type(m, env, args6[0])
        if st6 != "list[int]":
            unsup("sum on " + st6)
        sv6: int = gen_expr(m, f, env, args6[0])
        zero6: int = e_const_int(m, f, 0)
        return e_call_rt(m, f, "pa_list_sum_i64", IR_INT, [sv6, zero6])
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # R37 G13：format(v, spec) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
        if len(argsf) != 2:
            unsup("format argument count")
        atf: str = expr_type(m, env, argsf[0])
        stf: str = expr_type(m, env, argsf[1])
        if stf != IR_STR:
            unsup("format spec type " + stf)
        fnf: str = fmt_fn_for(atf)
        vf: int = gen_expr(m, f, env, argsf[0])
        sf: int = gen_expr(m, f, env, argsf[1])
        rf: int = e_call_rt(m, f, fnf, IR_STR, [vf, sf])
        rc_temp_push(m, f, rf)
        return rf
    if cnm == "ord":
        argso: list[Node] = maybe_grp(n, "args:")
        if len(argso) != 1:
            unsup("ord argument count")
        ato: str = expr_type(m, env, argso[0])
        if ato != IR_STR:
            unsup("ord(" + ato + ")")
        avo: int = gen_expr(m, f, env, argso[0])
        # 返回值是 int：stage0 不 push_temp。
        return e_call_rt(m, f, "pa_ord", IR_INT, [avo])
    if cnm == "chr":
        argsc: list[Node] = maybe_grp(n, "args:")
        if len(argsc) != 1:
            unsup("chr argument count")
        atc: str = expr_type(m, env, argsc[0])
        if atc != IR_INT and atc != IR_BOOL:
            unsup("chr(" + atc + ")")
        avc: int = gen_expr(m, f, env, argsc[0])
        avc = coerce(m, f, avc, atc, IR_INT)
        # 返回值是新串：stage0 只 push_temp（不登记 fresh）。
        rvc: int = e_call_rt(m, f, "pa_chr", IR_STR, [avc])
        rc_temp_push_borrowed(m, f, rvc)
        return rvc
    if cnm == "sorted":
        args8: list[Node] = maybe_grp(n, "args:")
        if len(args8) != 1:
            unsup("sorted argument count")
        st8: str = expr_type(m, env, args8[0])
        if st8 != "list[int]":
            unsup("sorted on " + st8)
        rev8: int = 0
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl[0:8] == "keyword " and gl != "args:":
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = 1
                elif ktxt == "Constant(False)":
                    rev8 = 0
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = gen_expr(m, f, env, args8[0])
        # stage0 的 pa_sorted_list 第 2 实参恒为 0；reverse=True 是排序后
        # 再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        zero8: int = e_const_int(m, f, 0)
        key8: int = e_const_str(m, f, intern_str(m, ""))
        r8: int = e_call_rt(m, f, "pa_sorted_list", "list[int]", [sv8, zero8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8 == 1:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    fi: int = fn_find(m, cnm)
    if fi <= 0:
        unsup("call to unknown function " + cnm)
    args: list[Node] = maybe_grp(n, "args:")
    want: list[str] = m.fn_params[fi - 1]
    if len(args) != len(want):
        unsup("call argument count mismatch: " + cnm)
    callee: int = gen_expr(m, f, env, fn0)
    argvs: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径）。
        expw3: str = m.expect
        m.expect = want[i]
        if want[i] == "big":
            atys.append("big")
            argvs.append(gen_big_value(m, f, env, args[i]))
        else:
            atys.append(expr_type(m, env, args[i]))
            argvs.append(gen_expr(m, f, env, args[i]))
        m.expect = expw3
        i += 1
    # stage0：实参全部求值后再按位置 coerce 到形参类型（-O0 指令序）。
    i = 0
    while i < len(args):
        argvs[i] = coerce(m, f, argvs[i], atys[i], want[i])
        i += 1
    rtyv: str = m.fn_rets[fi - 1]
    res: int = e_call_direct(m, f, m.fn_expected[fi - 1], rtyv, argvs)
    if is_heap(rtyv):
        # 调用的堆返回值带一份临时栈引用（语句边界 cleanup 兜底）。
        rc_temp_push(m, f, res)
    return res

# ── 局部名收集（复刻 typecheck hoist_scope_bindings 的遍历顺序）────────────
def hoist_add_target(tg: Node, out: list[str]) -> None:
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        return  # 属性赋值不是局部名绑定（R34 类字段）
    if tg.kind == "BIN" and tg.head == "Subscript":
        return  # 下标赋值不引入名字（R35 list[str]/list[int] 元素写）
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("destructuring / non-name assignment target")
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                hoist_add_target(grp(st, "target:")[0], out)
            else:
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # stage0 typecheck 的 hoist 走 if/else 两个体：else 里
                    # 首次绑定的局部名也必须进槽集合（否则赋值落到全局表）。
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            unsup("nested function definition")
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def written_names(stmts: list[Node], out: list[str]) -> None:
    # 本子集全部可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。用途：判定哪些堆形参要走「入口 retain +
    # 出口 release」（stage0 finalize_param_borrows 只删只读形参那对指令）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        written_names_add(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl == "body:" or gl == "orelse:":
                    written_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                written_names(og, out)
        elif k == "FOR":
            written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                written_names(og2, out)
        i += 1


def param_stored_list(pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # 被函数体写过的堆形参（形参序号）→ f.param_stored。
    w: list[str] = []
    written_names(body, w)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(pt[i]) == 1:
            j: int = 0
            while j < len(w):
                if w[j] == pn[i]:
                    out.append(i)
                    j = len(w)
                else:
                    j += 1
        i += 1
    return out


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]) == 1:
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # 函数体内的 global 声明：这些名字不得在局部提升（stage0 typecheck 的
    # hoist_globals 同口径）。本子集只用于把 global 名字从局部槽集合里排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: int = 0
                while v < len(out):
                    if out[v] == nmg:
                        foundg = 1
                    v += 1
                if foundg == 0:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


