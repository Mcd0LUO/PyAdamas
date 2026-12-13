# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_inherit.py —— R68 T-COV B05 新增段：@dataclass 编译期展开（自 lower_expr.py
# 切出，行限）+ 多继承基类解析/MRO/布局基类/字段前缀/方法查找/vtable 合并（无 super()）。
# 顺序契约：lower_methodargs.py → lower_inherit.py → lower_expr.py（各 harness 用显式文件列表
# 按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R41 G21/R59：@dataclass 编译期展开（canonical 裸 AST；stage0 dataclass.cpp 同口径）──
# 合成 __init__（本文件 dc_init_node）与 __repr__/__eq__（lower_expr2.py 的 dc_*_node）；
# 字段默认值/field()/frozen/继承/多装饰器/带参装饰器 → fail-closed（prescan 既有报错路径）。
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
    # R73 B12：字面量默认值字段的形参带默认值（stage0 typecheck/dataclass.cpp
    # 的 fn->args.defaults：默认值是字段 AnnAssign 的初值字面量；构造点由
    # bind_args 补齐）。非字面量默认值保持 fail-closed（stage0 也拒绝，除非
    # 能编译期折叠——本段不做折叠）。
    fn: Node = new_node("FUNCDEF", "FunctionDef(__init__)")
    fn.line = st.line
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    fnames: list[str] = []
    anns: list[Node] = []
    defs: list[Node] = []
    ndef: int = 0
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("dataclass field target")
            fnames.append(head_args(tg.head))
            anns.append(grp(b, "annotation:")[0])
            vg: list[Node] = maybe_grp(b, "value:")
            if len(vg) > 0:
                dv: Node = vg[0]
                if dv.kind == "LEAF" and dv.head[0:9] == "Constant(":
                    defs.append(dv)
                    ndef += 1
                else:
                    unsup("dataclass field " + head_args(tg.head) +
                          " default is not a literal constant")
            else:
                defs.append(Node())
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
    # 默认值只允许尾随字段（CPython：non-default argument follows default
    # argument 是 TypeError；stage0 dataclass.cpp 同样 reject）。
    seen_def: int = 0
    k2: int = 0
    while k2 < len(fnames):
        dv2: Node = defs[k2]
        if dv2.kind != "":
            seen_def = 1
            fn.defaults.append(dv2)
        elif seen_def == 1:
            unsup("dataclass non-default field " + fnames[k2] + " after default")
        k2 += 1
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
    dc_expand_repr_eq(st, bs)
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
            # R59 修（fixedpoint）：stage0 对 `from dataclasses import dataclass`
            # 在 -O0 产物里无运行期符号（实测 asm 无 pyadamas$dataclasses 引用），
            # 编译期消解后直接移除该语句，避免自举 stage2 链接缺符号。
            body.pop(i)
            continue
        if st.kind == "CLASSDEF" and len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]) == 1:
            dc_expand_class(st)
        i += 1

# ── R68 T-COV B05：多继承（基类解析 / MRO / 布局基类 / vtable 合并）──────────
# 本轮范围：多基类的布局前缀选择（MRO 里第一个有字段的基类，stage0
# docs/mi-layout.md §7）、多基类方法查找表合并、vtable 槽合并（槽按方法名全局
# 分配，MRO 前者胜）、sealed 集合按 MRO 更新、类体非标准语句按 stage0 口径
# 降级为类定义点后的模块级语句。**未建模**：adjustor thunk（非布局基类带字段
# 会被 mi_check_layout 拒绝，绝不静默错值）与 super()（ASM 侧无 super.vcall
# 发射，遇到由其它路径 fail-closed）。
def cls_name_in(ns: list[str], nm: str) -> int:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return 1
        i += 1
    return 0

def mi_mro_has(ms: list[int], c: int) -> int:
    i: int = 0
    while i < len(ms):
        if ms[i] == c:
            return 1
        i += 1
    return 0

def cls_mro_build(ci: Cls) -> None:
    # C3 线性化（stage0 typecheck/classdef.cpp 的 c3_merge 逐条对应）：
    # merge([基类1.mro, 基类2.mro, ..., [基类1, 基类2, ...]])。基类在定义序 →
    # 其 mro 已就绪。super() 的运行期查找按这条链（pa_super_lookup 走对象
    # 元数据 MRO），所以菱形/多基类顺序必须与 CPython/stage0 一致。
    while len(ci.mro) > 0:
        ci.mro.pop()
    # 快路径：无基类 / 单继承不建 seqs（C3 在这两种形态下退化为直接前缀）。
    if len(ci.bases) == 0:
        ci.mro.append(ci.cid)
        return
    if len(ci.bases) == 1:
        b0: int = ci.bases[0]
        ci.mro.append(ci.cid)
        if b0 >= 0 and b0 < len(CLASSES) and len(CLASSES[b0].mro) > 0:
            k0: int = 0
            while k0 < len(CLASSES[b0].mro):
                ci.mro.append(CLASSES[b0].mro[k0])
                k0 += 1
        else:
            ci.mro.append(b0)
        return
    seqs: list[list[int]] = []
    bi: int = 0
    while bi < len(ci.bases):
        b: int = ci.bases[bi]
        bm: list[int] = []
        if b >= 0 and b < len(CLASSES) and len(CLASSES[b].mro) > 0:
            k: int = 0
            while k < len(CLASSES[b].mro):
                bm.append(CLASSES[b].mro[k])
                k += 1
        else:
            bm.append(b)
        seqs.append(bm)
        bi += 1
    kb: list[int] = []
    bi = 0
    while bi < len(ci.bases):
        kb.append(ci.bases[bi])
        bi += 1
    seqs.append(kb)
    linear: list[int] = []
    if c3_merge(seqs, linear) == 0:
        unsup("cannot create a consistent method resolution order for class " + ci.name)
    ci.mro.append(ci.cid)
    k = 0
    while k < len(linear):
        ci.mro.append(linear[k])
        k += 1

def c3_merge(seqs: list[list[int]], out: list[int]) -> int:
    # stage0 c3_merge：每轮取「某个序列的表头、且不出现在任何序列尾部」的类。
    # seqs 是可变副本（调用方已拷贝），本函数会原地弹出表头。
    while 1:
        any_left: int = 0
        i: int = 0
        while i < len(seqs):
            if len(seqs[i]) > 0:
                any_left = 1
            i += 1
        if any_left == 0:
            return 1
        picked: int = 0
        i = 0
        while i < len(seqs):
            if len(seqs[i]) == 0:
                i += 1
                continue
            cand: int = seqs[i][0]
            in_tail: int = 0
            j: int = 0
            while j < len(seqs):
                other: list[int] = seqs[j]
                k: int = 1
                while k < len(other):
                    if other[k] == cand:
                        in_tail = 1
                        break
                    k += 1
                if in_tail == 1:
                    break
                j += 1
            if in_tail == 1:
                i += 1
                continue
            out.append(cand)
            j = 0
            while j < len(seqs):
                other = seqs[j]
                if len(other) > 0 and other[0] == cand:
                    other.pop(0)
                j += 1
            picked = 1
            break
        if picked == 0:
            return 0

def mi_scan_prefix(ci: Cls) -> None:
    # 隐式字段扫描前的继承字段名表（布局定稿前的近似前缀；按 MRO 序去重）。
    nf: list[str] = []
    nft: list[str] = []
    k: int = 1
    while k < len(ci.mro):
        bc: Cls = CLASSES[ci.mro[k]]
        j: int = 0
        while j < len(bc.fields):
            if cls_name_in(nf, bc.fields[j]) == 0:
                nf.append(bc.fields[j])
                nft.append(bc.field_tys[j])
            j += 1
        j = 0
        while j < len(bc.imp_names):
            if cls_name_in(nf, bc.imp_names[j]) == 0:
                nf.append(bc.imp_names[j])
                nft.append(bc.imp_tys[j])
            j += 1
        k += 1
    own: int = len(ci.fields)
    k = 0
    while k < len(ci.fields):
        nf.append(ci.fields[k])
        nft.append(ci.field_tys[k])
        k += 1
    ci.pre_field_n = len(nf) - own
    ci.fields = nf
    ci.field_tys = nft

def mi_layout_base(ci: Cls) -> int:
    # 布局基类 = MRO 里第一个**有字段**的基类（docs/mi-layout.md §7）。
    k: int = 1
    while k < len(ci.mro):
        if len(CLASSES[ci.mro[k]].fields) > 0:
            return ci.mro[k]
        k += 1
    return -1

def mi_finalize_layout(ci: Cls) -> None:
    # 布局定稿（基类已定稿、定义序）：[布局基类整块前缀] + [其它非前缀基类的
    # 自有字段块（MRO 序）] + 本类（显式+隐式）。记录非布局基类块起点。
    while len(ci.blk_cids) > 0:
        ci.blk_cids.pop()
    while len(ci.blk_starts) > 0:
        ci.blk_starts.pop()
    lb: int = mi_layout_base(ci)
    ci.layout_base_cid = lb
    nf: list[str] = []
    nft: list[str] = []
    if lb >= 0:
        bc0: Cls = CLASSES[lb]
        k: int = 0
        while k < len(bc0.fields):
            nf.append(bc0.fields[k])
            nft.append(bc0.field_tys[k])
            k += 1
    k = 1
    while k < len(ci.mro):
        c: int = ci.mro[k]
        if c != lb:
            inpre: int = 0
            if lb >= 0:
                inpre = mi_mro_has(CLASSES[lb].mro, c)
            if inpre == 0:
                bc: Cls = CLASSES[c]
                start: int = len(nf)
                added: int = 0
                j: int = 0
                while j < len(bc.own_fields):
                    if cls_name_in(nf, bc.own_fields[j]) == 0:
                        nf.append(bc.own_fields[j])
                        nft.append(bc.own_field_tys[j])
                        added += 1
                    j += 1
                if added > 0:
                    ci.blk_cids.append(c)
                    ci.blk_starts.append(start)
        k += 1
    np0: int = ci.pre_field_n
    own: int = len(ci.fields) - np0
    k = np0
    while k < len(ci.fields):
        nf.append(ci.fields[k])
        nft.append(ci.field_tys[k])
        k += 1
    ci.fields = nf
    ci.field_tys = nft
    ci.pre_field_n = len(nf) - own

def mi_check_layout(ci: Cls) -> None:
    # adjustor thunk 未建模：非布局基类的字段块一旦移位（块起点 != 0）就拒绝，
    # 避免领域静默错值（与 stage0 mi_guard 的「字段交错才拒」口径一致）。
    k: int = 0
    while k < len(ci.blk_cids):
        start: int = ci.blk_starts[k]
        if start != 0:
            unsup("multiple inheritance with non-layout base fields")
        k += 1

def mi_merge_vtable(ci: Cls) -> None:
    # vtable 槽合并：MRO 序前者胜（槽按方法名全局分配，见 CLASSES 的 vtable）。
    k: int = 1
    while k < len(ci.mro):
        b: Cls = CLASSES[ci.mro[k]]
        j: int = 0
        while j < len(b.vtable) and j < len(ci.vtable):
            if ci.vtable[j] < 0 and b.vtable[j] >= 0:
                ci.vtable[j] = b.vtable[j]
            j += 1
        k += 1

def mi_sealed_remove(ci: Cls) -> None:
    # 多基类祖先都不是 sealed（本模块只要有子类，调用点就必须保留虚分派）。
    k: int = 1
    while k < len(ci.mro):
        j: int = 0
        while j < len(SEALED_CIDS):
            if SEALED_CIDS[j] == ci.mro[k]:
                SEALED_CIDS.pop(j)
                j -= 1
            j += 1
        k += 1

def mi_flatten_class_bodies(body: list[Node]) -> None:
    # R68：类体里非「字段/方法/Pass」的语句按 stage0 class_lower 口径 = 类定义点
    # 之后的**模块级**语句（实测 stage0 -O0 IR：类对象创建后按序求值，如
    # tests/run/37_mi_classbody.py 的 print/if/log）。移到模块 body 的 classdef
    # 之后，让 globals 扫描与语句降级都按模块级处理。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            bs: list[Node] = grp(st, "body:")
            keep: list[Node] = []
            moved: list[Node] = []
            j: int = 0
            while j < len(bs):
                b: Node = bs[j]
                ok: int = 0
                if b.kind == "FUNCDEF":
                    ok = 1
                elif b.kind == "LEAF":
                    ok = 1
                elif b.kind == "LABELED" and (b.head == "AnnAssign" or b.head == "Assign"):
                    ok = 1
                if ok == 1:
                    keep.append(b)
                else:
                    moved.append(b)
                j += 1
            if len(moved) > 0:
                while len(bs) > 0:
                    bs.pop()
                j = 0
                while j < len(keep):
                    bs.append(keep[j])
                    j += 1
                j = 0
                while j < len(moved):
                    body.insert(i + 1 + j, moved[j])
                    j += 1
                i += len(moved)
        i += 1
