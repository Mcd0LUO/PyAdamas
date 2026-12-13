# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_import.py —— selfhost/lower_base.py 后续段（按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_ir.py → lower_decl.py → lower_decl_a.py → lower_import.py
# （各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    # 只建模「声明类自己写自己那份」。继承属性的 COW 写（子类建自己那份 +
    # __pa_cattr_own_<Cls>_<name> 标志）未建模 -> fail-closed。
    di: int = cls_cattr_decl(ci, name)
    if di < 0:
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    ty: str = ci.class_attr_tys[di]
    if ty == "":
        # 首次（类体）求值：值静态类型即类属性类型（stage0 typecheck 同口径）。
        ci.class_attr_tys[di] = vty
        ty = vty
    v = coerce(m, f, v, vty, ty)
    gi: int = cls_cattr_global(m, ci, name)
    store_global(m, f, gi, v)


def cb_reset(m: IrMod) -> None:
    while len(m.cb_names) > 0:
        m.cb_names.pop()
    while len(m.cb_vals) > 0:
        m.cb_vals.pop()
    while len(m.cb_tys) > 0:
        m.cb_tys.pop()
    while len(m.cb_attr_names) > 0:
        m.cb_attr_names.pop()
    while len(m.cb_attr_gis) > 0:
        m.cb_attr_gis.pop()
    while len(m.cb_attr_tys) > 0:
        m.cb_attr_tys.pop()


def cb_val_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_names):
        if m.cb_names[i] == name:
            return i
        i += 1
    return -1


def cb_attr_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_attr_names):
        if m.cb_attr_names[i] == name:
            return i
        i += 1
    return -1


def cb_note_val(m: IrMod, name: str, v: int, ty: str) -> None:
    i: int = cb_val_find(m, name)
    if i >= 0:
        m.cb_vals[i] = v
        m.cb_tys[i] = ty
        return
    m.cb_names.append(name)
    m.cb_vals.append(v)
    m.cb_tys.append(ty)


def cb_note_attr(m: IrMod, name: str, gi: int, ty: str) -> None:
    i: int = cb_attr_find(m, name)
    if i >= 0:
        m.cb_attr_gis[i] = gi
        m.cb_attr_tys[i] = ty
        return
    m.cb_attr_names.append(name)
    m.cb_attr_gis.append(gi)
    m.cb_attr_tys.append(ty)
def imp_ty_ok(ty: str) -> int:
    # hint_type_supported 的本子集镜像：标量/容器/local class 可跨轮定型。
    if ty == IR_INT or ty == IR_BOOL or ty == IR_STR or ty == IR_FLOAT:
        return 1
    if ty == "bytes" or ty == "u64" or ty == "big" or ty == "complex":
        return 1
    if ty_is_cls(ty) == 1:
        return 1
    if ty_is_list_ty(ty) == 1:
        return imp_ty_ok(list_inner_ty(ty))
    if ty_is_dict_ty(ty) == 1:
        ps: list[str] = ty_split_top(ty[5:len(ty) - 1])
        if len(ps) == 2:
            if imp_ty_ok(ps[0]) == 1 and imp_ty_ok(ps[1]) == 1:
                return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        es: list[str] = tuple_elem_tys(ty)
        i: int = 0
        while i < len(es):
            if imp_ty_ok(es[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def imp_rhs_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
               ts: list[str], ci: Cls, cn: list[str], cty: list[str],
               ctx: str) -> str:
    # 隐式字段初值的静态类型（最小推断：常量/形参/局部名/一元表达式/已见 self
    # 字段/类构造/列表字面量）。
    k: str = n.kind
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            i: int = 0
            while i < len(pn):
                if pn[i] == nm:
                    if pt[i] == IR_NONE:
                        # R61 B01：None join 按 stage0 add_implicit_field 口径退化
                        # 为 unknown（字段按注册表保守释放）。
                        return "unknown"
                    return pt[i]
                i += 1
            # R41 G21：局部名按顺序静态类型表定型（未知/多态 → fail-closed）。
            i = imp_env_find(ns, nm)
            if i >= 0:
                if ts[i] == "" or ts[i] == IR_NONE:
                    unsup("implicit field " + ctx + " initializer local " +
                          nm + " (局部类型未知/多态)")
                return ts[i]
            unsup("implicit field " + ctx + " initializer name " + nm +
                  " (非形参/局部推断未建模)")
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return "unknown"
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0:
                c0: str = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1: str = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                return IR_FLOAT
            return IR_INT
        unsup("implicit field " + ctx + " initializer leaf " + h)
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            # R39 G21：空 list 初值 = 元素类型洞，返回 "" 记成待回填；
            # 使用点（append 实参）证据唯一时回填 list[T]，否则 fail-closed。
            return ""
        et: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        i2: int = 1
        while i2 < len(n.kids):
            if imp_rhs_ty(n.kids[i2], pn, pt, ns, ts, ci, cn, cty, ctx) != et:
                unsup("implicit field " + ctx + " list elements differ in type")
            i2 += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            if fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
                cnm: str = head_args(fk[0].head)
                if ty_is_cls(cnm) == 1:
                    return cnm
                # R74 模块链：返回 unknown 的内建原语当隐式字段初值（weakref.py
                # 的 self._t = _weakref_new(obj) → stage0 字段类型 unknown）。
                if intrin_ret_ty(cnm) == "unknown":
                    return "unknown"
        unsup("implicit field " + ctx + " initializer call (非类构造未建模)")
    if k == "BIN" and n.head[0:11] == "Attribute(.":
        at: str = attr_self_name(n)
        if at != "":
            fi: int = cls_field_find(ci, at)
            if fi >= 0:
                return ci.field_tys[fi]
            i3: int = 0
            while i3 < len(cn):
                if cn[i3] == at:
                    return cty[i3]
                i3 += 1
            # R60 cov-class：类属性遮蔽出的隐式字段，初值类型 = 类属性类型。
            if cls_cattr_owner(ci, at) >= 0:
                return cls_cattr_ty(ci, at)
        unsup("implicit field " + ctx + " initializer attribute (非已知 self 字段)")
    if k == "BIN" and n.head[0:8] == "UnaryOp(":
        # R41 G21：一元表达式（UMap.before = -1 等）；按操作数静态类型定型
        # （stage0 typecheck/expr.cpp UnaryOp 规则：not→bool；~ 定宽保宽、
        # bool→int；+/- 上 bool→int、float/u64/big 保持）。
        uop: str = head_args(n.head)
        ut: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if uop == "not":
            return IR_BOOL
        if uop == "-" or uop == "+":
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == IR_FLOAT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary " + uop +
                  " on " + ut)
        if uop == "~":
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary ~ on " + ut)
        unsup("implicit field " + ctx + " initializer unary op " + uop)
    if k == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        lt: str = imp_rhs_ty(n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        rt: str = imp_rhs_ty(n.kids[1], pn, pt, ns, ts, ci, cn, cty, ctx)
        if op == "+" and lt == IR_STR and rt == IR_STR:
            return IR_STR
        if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
            return arith_ty(lt, rt, op)
        unsup("implicit field " + ctx + " initializer binop " + op)
    unsup("implicit field " + ctx + " initializer kind " + k + " " + n.head)
    return ""


def imp_add_write(ci: Cls, names: list[str], tys: list[str], hint: list[int],
                  seq: list[int], nm: str, ty: str, ctx: str) -> None:
    if cls_field_find(ci, nm) >= 0:
        return
    if cls_method_find(ci, nm) >= 0:
        unsup("assignment to method " + ci.name + "." + nm)
    if ty == IR_NONE:
        ty = "unknown"
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            # R39：空 list 洞（""）与具体写点共存时取具体类型（stage0 join
            # 口径 list[hole] ∪ list[T] = list[T]）；两个洞仍待使用点回填。
            if tys[i] == "" and ty != "":
                tys[i] = ty
                return
            # R61 B01：unknown 写点吸收（None join / object 域）；两侧都安全。
            if ty == "unknown":
                tys[i] = "unknown"
                return
            if tys[i] == "unknown":
                return
            if ty != "" and tys[i] != ty:
                unsup("implicit field " + ctx + " 写点类型不一致: " + tys[i] +
                      " / " + ty)
            return
        i += 1
    names.append(nm)
    tys.append(ty)
    hint.append(1)
    seq.append(len(names) - 1)


def imp_ann_ty(n: Node) -> str:
    # 局部变量注解的安全解码（只覆盖 ann_ty 的形态；其它返回 "" = 未知，
    # 不 fail-closed —— 该局部名只有参与隐式字段定型时才要求已知）。
    h: str = n.head
    if n.kind == "LEAF":
        if h == "Constant(None)":
            return IR_NONE
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "int":
                return IR_INT
            if nm == "bool":
                return IR_BOOL
            if nm == "str":
                return IR_STR
            if nm == "float":
                return IR_FLOAT
            if nm == "bytes":
                return "bytes"
            if nm == "u64":
                return "u64"
            if nm == "big":
                return "big"
            if ty_is_cls(nm) == 1:
                return nm
        return ""
    if n.kind != "BIN" or n.head != "Subscript":
        return ""
    if n.kids[0].kind != "LEAF" or n.kids[0].head[0:5] != "Name(":
        return ""
    cn: str = head_args(n.kids[0].head)
    if cn == "list":
        et: str = imp_ann_ty(n.kids[1])
        if et == "" or et == IR_NONE:
            return ""
        return "list[" + et + "]"
    if cn == "dict":
        tk: Node = n.kids[1]
        if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
            return ""
        kt: str = imp_ann_ty(tk.kids[0])
        vt: str = imp_ann_ty(tk.kids[1])
        if kt != IR_STR or vt == "" or vt == IR_NONE:
            return ""
        if vt != IR_INT and vt != IR_BOOL and vt != IR_STR and ty_is_cls(vt) != 1:
            return ""
        return "dict[" + kt + ", " + vt + "]"
    if cn == "tuple":
        tk2: Node = n.kids[1]
        parts: list[Node] = []
        if tk2.kind == "SEQ" and tk2.head == "Tuple":
            parts = tk2.kids
        else:
            parts.append(tk2)
        txt: str = "tuple["
        i: int = 0
        while i < len(parts):
            et2: str = imp_ann_ty(parts[i])
            if et2 == "" or et2 == IR_NONE:
                return ""
            if i > 0:
                txt += ", "
            txt += et2
            i += 1
        return txt + "]"
    return ""


def imp_scan_stmts(stmts: list[Node], ci: Cls, pn: list[str], pt: list[str],
                   ns: list[str], ts: list[str], names: list[str],
                   tys: list[str], hint: list[int], seq: list[int]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                vty: str = ""
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        at: str = attr_self_name(tg)
                        if at != "" and cls_field_find(ci, at) < 0:
                            if vty == "":
                                if cls_method_find(ci, at) >= 0:
                                    unsup("assignment to method " + ci.name +
                                          "." + at)
                                vty = imp_rhs_ty(grp(st, "value:")[0], pn, pt,
                                                 ns, ts, ci, names, tys,
                                                 ci.name + "." + at)
                            imp_add_write(ci, names, tys, hint, seq, at, vty,
                                          ci.name + "." + at)
                    j += 1
                # R41 G21：局部名类型（供后续 self.x = 局部名 定型）；保守：
                # 未知类型记 ""（后续使用 fail-closed），不同类型合并记 ""。
                vt: str = imp_use_expr_ty(grp(st, "value:")[0], pn, pt, ns, ts)
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            imp_env_set(ns, ts, head_args(tg2.head), vt)
                    j += 1
            elif h == "AnnAssign":
                # R41 G21：局部注解绑定（UMap.rehash 的 nb: list[int] 等）。
                tg0: Node = grp(st, "target:")[0]
                if tg0.kind == "LEAF" and tg0.head[0:5] == "Name(":
                    ag0: list[Node] = maybe_grp(st, "annotation:")
                    ty0: str = ""
                    if len(ag0) == 1:
                        ty0 = imp_ann_ty(ag0[0])
                    imp_env_set(ns, ts, head_args(tg0.head), ty0)
                at2: str = attr_self_name(grp(st, "target:")[0])
                if at2 != "" and cls_field_find(ci, at2) < 0 and cls_method_find(ci, at2) < 0:
                    ty2: str = ann_ty(grp(st, "annotation:")[0])
                    if sup_ty(ty2) == 0:
                        unsup("implicit field " + ci.name + "." + at2 +
                              " annotation " + ty2)
                    imp_add_write(ci, names, tys, hint, seq, at2, ty2,
                                  ci.name + "." + at2)
            elif h == "AugAssign":
                at3: str = attr_self_name(grp(st, "target:")[0])
                if at3 != "" and cls_field_find(ci, at3) < 0:
                    found3: int = 0
                    j3: int = 0
                    while j3 < len(names):
                        if names[j3] == at3:
                            found3 = 1
                        j3 += 1
                    if found3 == 0:
                        unsup("implicit field " + ci.name + "." + at3 +
                              " 首写是 AugAssign (读点类型未建模)")
        if k == "FUNCDEF":
            i += 1
            continue
        j2: int = 0
        while j2 < len(st.groups):
            lab: str = st.groups[j2].label
            if lab == "body:" or lab == "orelse:":
                imp_scan_stmts(st.groups[j2].kids, ci, pn, pt, ns, ts,
                               names, tys, hint, seq)
            j2 += 1
        i += 1


def imp_mark_ext_target(kids: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(kids):
        t: Node = kids[i]
        if t.kind == "BIN" and t.head[0:11] == "Attribute(.":
            b: Node = t.kids[0]
            if not (b.kind == "LEAF" and b.head == "Name(self)"):
                out.append(t.head[11:len(t.head) - 1])
        elif t.kind == "SEQ" or (t.kind == "BIN" and t.head == "Tuple"):
            imp_mark_ext_target(t.kids, out)
        i += 1


def imp_collect_ext(stmts: list[Node], out: list[str]) -> None:
    # 全模块外部字段写（接收者不是字面 self）→ stage0 记 bad，放弃定型。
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
                        imp_mark_ext_target(st.groups[j].kids, out)
                    j += 1
            elif h == "AnnAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
            elif h == "AugAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
        if k == "FUNCDEF" or k == "CLASSDEF":
            j2: int = 0
            while j2 < len(st.groups):
                if st.groups[j2].label == "body:":
                    imp_collect_ext(st.groups[j2].kids, out)
                j2 += 1
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j3: int = 0
            while j3 < len(st.groups):
                lab3: str = st.groups[j3].label
                if lab3 == "body:" or lab3 == "orelse:":
                    imp_collect_ext(st.groups[j3].kids, out)
                j3 += 1
        i += 1


def imp_name_in(ns: list[str], nm: str) -> int:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return 1
        i += 1
    return 0


def imp_sort_names(ns: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(ns):
        j: int = 0
        while j < len(out) and out[j] < ns[i]:
            j += 1
        out.append("")
        k: int = len(out) - 1
        while k > j:
            out[k] = out[k - 1]
            k -= 1
        out[j] = ns[i]
        i += 1
    return out


def imp_scan_class(ci: Cls, ext: list[str]) -> None:
    # 第一遍（准备）：收集写点证据。空 list 初值记成「类型洞」（ty=""），
    # 等 imp_infer_holes 从使用点回填后，再由 imp_layout_class 定稿布局。
    names: list[str] = []
    tys: list[str] = []
    hint: list[int] = []
    seq: list[int] = []
    j: int = 0
    while j < len(ci.method_defs):
        # R41 G21：每个方法独立的局部名类型表（形参表之外）。
        ns: list[str] = []
        ts: list[str] = []
        imp_scan_stmts(grp(ci.method_defs[j], "body:"), ci, ci.method_pnames[j],
                       ci.method_ptys[j], ns, ts, names, tys, hint, seq)
        j += 1
    if len(names) == 0:
        return
    i: int = 0
    while i < len(names):
        if tys[i] == "":
            hint[i] = 0
        elif imp_ty_ok(tys[i]) == 0:
            hint[i] = 0
        if imp_name_in(ext, names[i]) == 1:
            hint[i] = 0
        i += 1
    ci.imp_names = names
    ci.imp_tys = tys
    ci.imp_hint = hint
    ci.imp_seq = seq


def imp_layout_class(ci: Cls) -> None:
    names: list[str] = ci.imp_names
    if len(names) == 0:
        return
    tys: list[str] = ci.imp_tys
    hint: list[int] = ci.imp_hint
    seq: list[int] = ci.imp_seq
    # 布局：显式字段（已有）→ 可定型隐式字段（字典序）→ 不可定型（首写序）。
    hn: list[str] = []
    i: int = 0
    while i < len(names):
        if hint[i] == 1:
            hn.append(names[i])
        i += 1
    hn = imp_sort_names(hn)
    i = 0
    while i < len(hn):
        k: int = 0
        while names[k] != hn[i]:
            k += 1
        ci.fields.append(names[k])
        ci.field_tys.append(tys[k])
        i += 1
    i = 0
    while i < len(seq):
        k2: int = seq[i]
        if hint[k2] == 0:
            ci.fields.append(names[k2])
            ci.field_tys.append(tys[k2])
        i += 1

# ── R39 G21：隐式字段空 list 类型洞的使用点回填 ─────────────────────────
# stage0 typecheck 口径：`self.x = []` 初值类型是 list[fresh_hole]，使用点
# （append 实参 / 元素写点）原地填洞；R31 hint 迭代收敛后字段按可定型布局。
# 本实现是单遍静态近似：扫所有类方法与模块函数的方法体（维护局部名类型表），
# 取「元素使用点」（append 实参）的类型证据；证据唯一 → 回填 list[T]；
# 无证据 / 证据不一致（多态）→ fail-closed，绝不猜。
IMP_FN_NAMES: list[str] = []
IMP_FN_RETS: list[str] = []


def imp_init_fn_table(body: list[Node]) -> None:
    while len(IMP_FN_NAMES) > 0:
        IMP_FN_NAMES.pop()
    while len(IMP_FN_RETS) > 0:
        IMP_FN_RETS.pop()
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            IMP_FN_NAMES.append(head_args(st.head))
            IMP_FN_RETS.append(ret_ty(st))
        i += 1


def imp_cls_index(name: str) -> int:
    i: int = 0
    while i < len(CLASSES):
        if CLASSES[i].name == name:
            return i
        i += 1
    return -1


def imp_env_find(ns: list[str], nm: str) -> int:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return i
        i += 1
    return -1


def imp_env_set(ns: list[str], ts: list[str], nm: str, ty: str) -> None:
    # 使用点扫描的局部名类型表：重复绑定同类型保持；不同类型/未知 → 记未知
    # （保守：后续证据不采信，宁可 fail-closed）。
    i: int = imp_env_find(ns, nm)
    if i < 0:
        ns.append(nm)
        ts.append(ty)
        return
    if ts[i] != ty:
        ts[i] = ""


def imp_use_call_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
                    ts: list[str]) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    attr: str = ""
    bty: str = ""
    ci: int = -1
    mi: int = -1
    cnm: str = ""
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        attr = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            return ""
        bty = imp_use_expr_ty(fn0.kids[0], pn, pt, ns, ts)
        if bty == IR_STR:
            if attr == "encode":
                return "bytes"
            return ""
        if bty == "bytes":
            if attr == "decode":
                return IR_STR
            return ""
        ci = imp_cls_index(bty)
        if ci < 0:
            return ""
        mi = cls_method_find(CLASSES[ci], attr)
        if mi < 0:
            return ""
        return CLASSES[ci].method_rets[mi]
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        return ""
    cnm = head_args(fn0.head)
    if imp_cls_index(cnm) >= 0:
        return cnm
    if cnm == "len" or cnm == "ord" or cnm == "int":
        return IR_INT
    if cnm == "float":
        return IR_FLOAT
    if cnm == "str" or cnm == "chr" or cnm == "repr" or cnm == "format":
        return IR_STR
    if cnm == "open":
        return IR_FILE
    if cnm == "list":
        args0: list[Node] = maybe_grp(n, "args:")
        if len(args0) == 1:
            at0: str = imp_use_expr_ty(args0[0], pn, pt, ns, ts)
            if at0 == IR_STR:
                return "list[str]"
            if ty_is_list_ty(at0) == 1:
                return at0
        return ""
    i: int = 0
    while i < len(IMP_FN_NAMES):
        if IMP_FN_NAMES[i] == cnm:
            return IMP_FN_RETS[i]
        i += 1
    return ""


def imp_use_expr_ty(n: Node, pn: list[str], pt: list[str], ns: list[str],
                    ts: list[str]) -> str:
    # 使用点扫描的最小静态类型（只服务「append 实参类型」证据；推不出返回 ""）。
    k: str = n.kind
    h: str = ""
    nm: str = ""
    i: int = 0
    inner: str = ""
    c0: str = ""
    c1: str = ""
    et: str = ""
    ti: str = ""
    op: str = ""
    lt: str = ""
    rt: str = ""
    bt: str = ""
    attr: str = ""
    bt2: str = ""
    op2: str = ""
    ot: str = ""
    t0: str = ""
    t1: str = ""
    t2: str = ""
    fi2: int = -1
    if k == "LEAF":
        h = n.head
        if h[0:5] == "Name(":
            nm = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            i = 0
            while i < len(pn):
                if pn[i] == nm:
                    return pt[i]
                i += 1
            i = imp_env_find(ns, nm)
            if i >= 0:
                return ts[i]
            return ""
        if h[0:9] == "Constant(":
            inner = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0:
                c0 = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1 = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0:
                return IR_FLOAT
            return IR_INT
        return ""
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            return ""
        et = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
        if et == "":
            return ""
        i = 1
        while i < len(n.kids):
            ti = imp_use_expr_ty(n.kids[i], pn, pt, ns, ts)
            if ti == et:
                i += 1
                continue
            if (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                return ""
            i += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CMP":
        return IR_BOOL
    if k == "CALL":
        return imp_use_call_ty(n, pn, pt, ns, ts)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            op = head_args(h)
            lt = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            rt = imp_use_expr_ty(n.kids[1], pn, pt, ns, ts)
            if op == "+" and lt == IR_STR and rt == IR_STR:
                return IR_STR
            if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
                return arith_ty(lt, rt, op)
            return ""
        if h == "Subscript":
            bt = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if bt == IR_STR:
                return IR_STR
            if ty_is_list_ty(bt) == 1:
                return list_inner_ty(bt)
            return dict_val_ty(bt)
        if h[0:11] == "Attribute(.":
            attr = h[11:len(h) - 1]
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    return "list[str]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                return ""
            bt2 = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            i = imp_cls_index(bt2)
            if i < 0:
                return ""
            fi2 = cls_field_find(CLASSES[i], attr)
            if fi2 < 0:
                return ""
            return CLASSES[i].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op2 = head_args(h)
            if op2 == "not":
                return IR_BOOL
            ot = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if op2 == "-":
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            if op2 == "~":
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            return ""
        if h[0:7] == "BoolOp(":
            t0 = imp_use_expr_ty(n.kids[0], pn, pt, ns, ts)
            if t0 != IR_INT and t0 != IR_BOOL and t0 != IR_STR and t0 != IR_FLOAT:
                return ""
            i = 1
            while i < len(n.kids):
                ti = imp_use_expr_ty(n.kids[i], pn, pt, ns, ts)
                if ti == t0:
                    i += 1
                    continue
                if (ti == IR_INT or ti == IR_BOOL) and (t0 == IR_INT or t0 == IR_BOOL):
                    t0 = IR_INT
                else:
                    return ""
                i += 1
            return t0
        return ""
    if k == "LABELED" and n.head == "IfExp":
        t1 = imp_use_expr_ty(grp(n, "body:")[0], pn, pt, ns, ts)
        t2 = imp_use_expr_ty(grp(n, "orelse:")[0], pn, pt, ns, ts)
        if t1 == t2:
            return t1
        if (t1 == IR_INT or t1 == IR_BOOL) and (t2 == IR_INT or t2 == IR_BOOL):
            return IR_INT
        return ""
    return ""


def imp_body_label(lab: str) -> int:
    if lab == "body:" or lab == "orelse:" or lab == "finally:":
        return 1
    if len(lab) > 7 and lab[0:7] == "except ":
        return 1
    return 0


def imp_hole_find(bty: str, fname: str, hci: list[int], hfi: list[int]) -> int:
    ci_i: int = imp_cls_index(bty)
    if ci_i < 0:
        return -1
    j: int = 0
    while j < len(CLASSES[ci_i].imp_names):
        if CLASSES[ci_i].imp_names[j] == fname and CLASSES[ci_i].imp_tys[j] == "":
            h: int = 0
            while h < len(hci):
                if hci[h] == ci_i and hfi[h] == j:
                    return h
                h += 1
            return -1
        j += 1
    return -1


def imp_hole_note(cand: list[str], multi: list[int], h: int, ty: str) -> None:
    if ty == "":
        return
    if ty == IR_NONE:
        multi[h] = 1
        return
    if cand[h] == "":
        cand[h] = ty
        return
    if cand[h] != ty:
        multi[h] = 1


def imp_hole_walk(n: Node, pn: list[str], pt: list[str], ns: list[str],
                  ts: list[str], hci: list[int], hfi: list[int],
                  cand: list[str], multi: list[int]) -> None:
    k: str = n.kind
    fk: list[Node] = []
    at: str = ""
    recv: Node = Node()
    fnm: str = ""
    bty: str = ""
    hi: int = -1
    args: list[Node] = []
    aty: str = ""
    i: int = 0
    j: int = 0
    if k == "CALL":
        fk = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head[0:11] == "Attribute(.":
            at = fk[0].head[11:len(fk[0].head) - 1]
            if at == "append":
                recv = fk[0].kids[0]
                if recv.kind == "BIN" and recv.head[0:11] == "Attribute(.":
                    fnm = recv.head[11:len(recv.head) - 1]
                    bty = imp_use_expr_ty(recv.kids[0], pn, pt, ns, ts)
                    hi = imp_hole_find(bty, fnm, hci, hfi)
                    if hi >= 0:
                        args = maybe_grp(n, "args:")
                        if len(args) == 1:
                            aty = imp_use_expr_ty(args[0], pn, pt, ns, ts)
                            imp_hole_note(cand, multi, hi, aty)
    i = 0
    while i < len(n.groups):
        if imp_body_label(n.groups[i].label) == 0:
            j = 0
            while j < len(n.groups[i].kids):
                imp_hole_walk(n.groups[i].kids[j], pn, pt, ns, ts, hci, hfi,
                              cand, multi)
                j += 1
        i += 1
    i = 0
    while i < len(n.kids):
        imp_hole_walk(n.kids[i], pn, pt, ns, ts, hci, hfi, cand, multi)
        i += 1


def imp_hole_scan_stmts(stmts: list[Node], pn: list[str], pt: list[str],
                        ns: list[str], ts: list[str], hci: list[int],
                        hfi: list[int], cand: list[str],
                        multi: list[int], top: int) -> None:
    # top=1：模块顶层语句（使用全局名类型表；函数/类体由调用方另行扫描）。
    i: int = 0
    j: int = 0
    j2: int = 0
    st: Node = Node()
    k: str = ""
    h: str = ""
    tg: Node = Node()
    ag: list[Node] = []
    ty0: str = ""
    vals: list[Node] = []
    vty: str = ""
    tg2: Node = Node()
    ig: list[Node] = []
    tty: str = ""
    ity: str = ""
    tgs: list[Node] = []
    while i < len(stmts):
        st = stmts[i]
        k = st.kind
        if top == 1 and (k == "FUNCDEF" or k == "CLASSDEF"):
            i += 1
            continue
        if k == "LABELED":
            h = st.head
            if h == "AnnAssign":
                tg = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    ag = maybe_grp(st, "annotation:")
                    ty0 = ""
                    if len(ag) == 1:
                        ty0 = ann_ty(ag[0])
                    imp_env_set(ns, ts, head_args(tg.head), ty0)
            elif h == "Assign":
                vals = grp(st, "value:")
                vty = imp_use_expr_ty(vals[0], pn, pt, ns, ts)
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2 = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            imp_env_set(ns, ts, head_args(tg2.head), vty)
                    j += 1
        elif k == "FOR":
            ig = maybe_grp(st, "iter:")
            tty = ""
            if len(ig) == 1:
                ity = imp_use_expr_ty(ig[0], pn, pt, ns, ts)
                if ity == IR_STR:
                    tty = IR_STR
                else:
                    tty = container_elem_ty(ity)
                # R74 模块链：bytes 迭代元素是单字节 int（hashlib/hmac 的
                # `for b in data: self.data.append(b)` 隐式字段洞证据）。
                if ity == "bytes":
                    tty = IR_INT
            tgs = maybe_grp(st, "target:")
            if len(tgs) == 1 and tgs[0].kind == "LEAF" and tgs[0].head[0:5] == "Name(":
                imp_env_set(ns, ts, head_args(tgs[0].head), tty)
        imp_hole_walk(st, pn, pt, ns, ts, hci, hfi, cand, multi)
        j2 = 0
        while j2 < len(st.groups):
            if imp_body_label(st.groups[j2].label) == 1:
                imp_hole_scan_stmts(st.groups[j2].kids, pn, pt, ns, ts, hci,
                                    hfi, cand, multi, 0)
            j2 += 1
        i += 1


def imp_infer_holes(m: IrMod, body: list[Node], ext: list[str]) -> None:
    # 空 list 隐式字段的类型洞回填：扫全模块使用点，单态证据唯一才回填。
    hci: list[int] = []
    hfi: list[int] = []
    cand: list[str] = []
    multi: list[int] = []
    i: int = 0
    j: int = 0
    ci: Cls = Cls(-1, "")
    ns: list[str] = []
    ts: list[str] = []
    st: Node = Node()
    ns2: list[str] = []
    ts2: list[str] = []
    h: int = 0
    ci2: Cls = Cls(-1, "")
    j2: int = 0
    nm: str = ""
    ctx: str = ""
    while i < len(CLASSES):
        j = 0
        while j < len(CLASSES[i].imp_tys):
            if CLASSES[i].imp_tys[j] == "":
                hci.append(i)
                hfi.append(j)
                cand.append("")
                multi.append(0)
            j += 1
        i += 1
    if len(hci) == 0:
        return
    imp_init_fn_table(body)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        j = 0
        while j < len(ci.method_defs):
            ns = []
            ts = []
            imp_hole_scan_stmts(grp(ci.method_defs[j], "body:"),
                                ci.method_pnames[j], ci.method_ptys[j],
                                ns, ts, hci, hfi, cand, multi, 0)
            j += 1
        i += 1
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "FUNCDEF":
            ns2 = []
            ts2 = []
            fim: int = fn_find(m, head_args(st.head))
            if fim > 0:
                imp_hole_scan_stmts(grp(st, "body:"), abi_param_names(st),
                                    m.fn_params[fim - 1], ns2, ts2, hci, hfi,
                                    cand, multi, 0)
        i += 1
    ns3: list[str] = []
    ts3: list[str] = []
    imp_hole_scan_stmts(body, [], [], ns3, ts3, hci, hfi, cand, multi, 1)
    h = 0
    while h < len(hci):
        ci2 = CLASSES[hci[h]]
        j2 = hfi[h]
        nm = ci2.imp_names[j2]
        ctx = "implicit field " + ci2.name + "." + nm + " = []"
        if multi[h] == 1:
            unsup(ctx + " 类型洞多态（使用点元素类型不一致，fail-closed）")
        if cand[h] == "":
            unsup(ctx + " 类型洞无使用点证据（append/元素使用未建模，fail-closed）")
        if imp_ty_ok(cand[h]) == 0:
            unsup(ctx + " 类型洞元素类型不支持: " + cand[h])
        ci2.imp_tys[j2] = "list[" + cand[h] + "]"
        if imp_name_in(ext, nm) == 1:
            ci2.imp_hint[j2] = 0
        else:
            ci2.imp_hint[j2] = 1
        h += 1


# ── R59 m4-parity：lang_gaps 模式（stage0 program_wants_lang_gaps 的 canonical 复刻）──
# stage0 判据（src/main.cpp 0.951）：模块顶层某个 ClassDef 的**装饰器**是
# dataclass 形态（Name(dataclass) / Attribute(.*.dataclass) / 这两种的 Call），
# 且被编译文件是项目文件（非 stdlib //python3.x/ 路径）。canonical 输入都是显式
# 项目文件，这里只复刻装饰器判据（stdlib 路径豁免不做）。命中后 stage0：
# PYADAMAS_LANG_GAPS 显式指定时优先于按需模式，并通过 tt_compute 强制标签。
LANG_GAPS: list[int] = [0]
TYPE_TAGS: list[int] = [0]
PROGRAM_TAGS: list[int] = [0]  # CLI 模块闭包统一的标签 ABI（不影响单文件 canonical）
LG_FUNC_TY: str = "func(unknown=?, **unknown) -> unknown"
LG_DC_NAME: str = "dataclass"

def lg_on() -> int:
    return LANG_GAPS[0]

def lower_type_tags() -> int:
    # asm 侧（parse_ir / IR 快加载）取 lower 的 type_tags 判定（进程内交接；
    # canonical 单模块）。含 lang_gaps 强制开与 stage0 的按需开两种来源。
    return TYPE_TAGS[0]

def tt_env() -> int:
    # stage0 main.cpp 的 PYADAMAS_TYPE_TAGS 三态：1 强制开 / 0 强制关 / 未设 -1。
    v = os.getenv("PYADAMAS_TYPE_TAGS")
    if v == None:
        return -1
    # 收窄成 str 再比字面量：L5 自身由 stage0 -O2 编译，Optional[str] == 字面量
    # 的 IR 形态（str | None 的 cmp.eq）会走指针比较（C++ 契约档语义），
    # 静态 str 才走内容比较。
    v2: str = v
    if v2 == "1":
        return 1
    if v2 == "0":
        return 0
    return -1

def tt_compute(srcpath: str) -> int:
    # stage0 prepare_program 的 type_tags 优先级复刻（canonical 单模块 = p.order
    # 单元素口径）：lang_gaps 强制开 > env=1 > env=0 > 源码按需。
    # 按需判据与 stage0 program_wants_type_tags 一致：**源码包含** isinstance
    #（不看 AST，注释/字符串命中同样开启 —— 误报代价只是 unknown 值多一个 tag 字）。
    if LANG_GAPS[0] == 1 or PROGRAM_TAGS[0] == 1:
        return 1
    e: int = tt_env()
    if e >= 0:
        return e
    src: str = read_source(srcpath)
    if src.find("isinstance") >= 0:
        return 1
    return 0

def lg_is_dc_dec(d: Node) -> int:
    # 装饰器表达式 → 是否 dataclass（stage0 decorator_is_dataclass 同口径：
    # 裸名、点号成员、以及这两种的调用形态）。
    n: Node = d
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) != 1:
            return 0
        n = fk[0]
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        if head_args(n.head) == LG_DC_NAME:
            return 1
        return 0
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        if n.head[11:len(n.head) - 1] == LG_DC_NAME:
            return 1
    return 0

def lg_module_uses_dataclass(body: list[Node]) -> int:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            j: int = 0
            while j < len(st.dec_exprs):
                if lg_is_dc_dec(st.dec_exprs[j]) == 1:
                    return 1
                j += 1
        i += 1
    return 0

def lg_setup(body: list[Node], srcpath: str) -> None:
    dynbig_scan_stmts(body)
    override = os.getenv("PYADAMAS_LANG_GAPS")
    if override == None:
        LANG_GAPS[0] = lg_module_uses_dataclass(body)
    else:
        flag: str = override
        LANG_GAPS[0] = 0 if flag == "0" else 1
    TYPE_TAGS[0] = tt_compute(srcpath)

def lg_func_ty() -> str:
    return LG_FUNC_TY

def lg_binding_of(nm: str, mod: str) -> str:
    # lang_gaps 的 `from dataclasses import dataclass` 绑定（stage0 native
    # import 成员类型：func(unknown=?, **unknown) -> unknown）。
    if LANG_GAPS[0] == 1 and mod == "dataclasses" and nm == LG_DC_NAME:
        return ""  # R59 修：compile-time 消解，无运行期绑定
    return ""

def lg_is_dc_import(n: Node) -> int:
    if LANG_GAPS[0] == 0:
        return 0
    if n.kind != "LEAF" or n.head != "ImportFrom(dataclasses)":
        return 0
    if len(n.labels) != 1 or n.labels[0] != LG_DC_NAME:
        return 0
    return 1

def lg_emit_dc_import(m: IrMod, f: IrFn, n: Node) -> int:
    # R59 修（fixedpoint）：stage0 对 `from dataclasses import dataclass` 在
    # -O0 产物里**不发射任何运行期符号**（compile-time 装饰器消解；实测 stage0
    # asm 无 pyadamas$dataclasses 引用）。此前按 lang_gaps 无条件发射
    # import.module + extern 绑定，导致自举 stage2（pa 编 L5，L5 自身含
    # `from dataclasses import dataclass`）链接期缺 `pyadamas$dataclasses$v$0$init`
    # 定义而失败。这里保持 stage0 口径：该 import 编译期消解、不发射。
    if lg_is_dc_import(n) == 0:
        return 0
    return 0
    if mod_is_toplevel_label(f.label) == 0:
        unsup("dataclasses import inside function")
    pymod_emit_import(m, f, "dataclasses")
    ge: int = pymod_extern_global(m, "dataclasses", LG_DC_NAME, LG_FUNC_TY)
    v: int = e_load_global(m, f, ge, LG_FUNC_TY)
    rc_inc(m, f, v)
    gi: int = gfind(m, LG_DC_NAME)
    if gi < 0:
        unsup("dataclass binding global missing")
    old: int = e_load_global(m, f, gi, LG_FUNC_TY)
    e_store_global_raw(m, f, gi, v)
    rc_dec(m, f, old)
    return 1

def cls_id_hash(s: str) -> int:
    # stage0 src/ir/module_symbols.cpp fnv1a64（类 id；有符号 int64 文本口径）。
    # 末尾用 cast_u64→cast_i64 归一化符号（pyadamas 的 int 本就是 i64 位模式；
    # CPython 侧 shim 用同两内建做补码回绕，两边一致）。
    data: list[int] = u_utf8(s)
