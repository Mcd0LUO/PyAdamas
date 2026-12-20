# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_inherit.py —— T-COV B05 新增段：@dataclass 编译期展开（自 lower_expr.py
# 切出，行限）+ 多继承基类解析/MRO/布局基类/字段前缀/方法查找/vtable 合并（无 super()）。
# 顺序契约：lower_methodargs.py → lower_inherit.py → lower_expr.py（各 harness 用显式文件列表
# 按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── G21/@dataclass 编译期展开（canonical 裸 AST；stage0 dataclass.cpp 同口径）──
# 合成 __init__（本文件 dc_init_node）与 __repr__/__eq__（lower_expr2.py 的 dc_*_node）；
# 字段默认值/field()/frozen/继承/多装饰器/带参装饰器 → fail-closed（prescan 既有报错路径）。
def dc_dec_head(d: Node) -> str:
    # 装饰器表达式 -> 被装饰对象名（仅裸名与点号形态；其它返回 ""）。
    h: str = d.head
    if d.kind == "LEAF" and h.startswith("Name("):
        return head_args(h)
    if d.kind == "BIN" and h.startswith("Attribute(."):
        b: Node = d.kids[0]
        if is_name_expr(b):
            return head_args(b.head) + "." + h[11:len(h) - 1]
    return ""

def dc_is_dataclass_dec(d: Node) -> bool:
    n: str = dc_dec_head(d)
    if n in ("dataclass", "dataclasses.dataclass"):
        return True
    return False

def dc_is_dc_import(n: Node) -> bool:
    # `from dataclasses import dataclass`（仅裸名）：编译期展开后无运行期含义。
    if n.kind != "LEAF" or n.head != "ImportFrom(dataclasses)":
        return False
    if len(n.labels) != 1:
        return False
    return n.labels[0] == "dataclass"

def dc_module_has_dataclass(body: list[Node]) -> bool:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            j: int = 0
            while j < len(st.dec_exprs):
                if dc_is_dataclass_dec(st.dec_exprs[j]):
                    return True
                j += 1
        i += 1
    return False


LOCAL_DC_QUAL: dict[str, str] = {}


def dc_display_name(st: Node) -> str:
    nm: str = head_args(st.head)
    if nm in LOCAL_DC_QUAL:
        return LOCAL_DC_QUAL[nm]
    return nm


# Function-local class layouts are needed by inference, but their statements must
# execute inside the declaring function. Do not insert them into module.kids.
def local_class_mentions(n: Node, name: str) -> bool:
    if n.kind == "LEAF" and n.head == "Name(" + name + ")":
        return True
    if n.kind == "FUNCDEF" and head_args(n.head) == name:
        return True
    if n.kind == "CLASSDEF" and head_args(n.head) == name:
        return True
    for ch in n.kids:
        if local_class_mentions(ch, name):
            return True
    for g in n.groups:
        for kid in g.kids:
            if local_class_mentions(kid, name):
                return True
    return False


def local_class_uses(n: Node, name: str) -> None:
    # Local class values cannot be passed around as a singleton module class.
    if n.kind == "LEAF" and n.head == "Name(" + name + ")":
        unsup("local class escapes constructor/type position: " + name)
    if n.kind == "CLASSDEF":
        return
    check: bool = False
    if n.kind == "CALL":
        callee: list[Node] = maybe_grp(n, "func:")
        check = len(callee) == 1 and callee[0].head == "Name(isinstance)"
    for group in n.groups:
        if group.label == "annotation:" or group.label == "returns:":
            continue
        for i in range(len(group.kids)):
            child: Node = group.kids[i]
            if group.label == "func:" and child.head == "Name(" + name + ")":
                continue
            if check and group.label == "args:" and i == 1:
                continue
            local_class_uses(child, name)
    for ch in n.kids:
        local_class_uses(ch, name)


def local_class_check(st: Node, owner: Node, body: list[Node], pos: int) -> None:
    name: str = head_args(st.head)
    # Layout indices are still module-wide. Reject conflicting uses rather than
    # letting a lexical definition capture a global (or vice versa).
    for top in body:
        if top.kind != "FUNCDEF" or head_args(top.head) != head_args(owner.head):
            if local_class_mentions(top, name):
                unsup("local class name reused outside declaring function: " + name)
    if idx_in_list(name, arg_pos_params(owner)) >= 0:
        unsup("local class shadows parameter " + name)
    stmts: list[Node] = grp(owner, "body:")
    for i in range(pos):
        if local_class_mentions(stmts[i], name):
            unsup("local class referenced before definition: " + name)
    for j in range(pos + 1, len(stmts)):
        local_class_uses(stmts[j], name)
    # A method closure would need a per-invocation environment, not just a vtable.
    outer: list[str] = def_local_names(owner)
    for item in grp(st, "body:"):
        if item.kind == "FUNCDEF":
            refs: list[str] = []
            nested_free_names(item, refs)
            for ref in refs:
                if idx_in_list(ref, outer) >= 0:
                    unsup("local method captures outer variable " + ref)
        elif item.kind == "LABELED" and item.head == "AnnAssign":
            vs: list[Node] = maybe_grp(item, "value:")
            if len(vs) > 0 and cls_lit_ty(vs[0]) == "":
                unsup("nonliteral class default in local class " + name)
        elif item.kind != "LEAF" or item.head != "Pass":
            unsup("unsupported local class statement " + item.head)


def bytes_tuple_ok(ty: str) -> bool:
    if ty_is_tuple_ty(ty) == 0:
        return False
    for element in tuple_elem_tys(ty):
        if element != IR_INT and element != IR_BOOL:
            return False
    return True


def gen_empty_list_call(m: IrMod, f: IrFn, n: Node) -> int:
    if call_has_keywords(n) == 1:
        unsup("list() keyword arguments")
    out: int = e_list_new(m, f, [], "list[unknown]")
    rc_temp_push(m, f, out)
    return out


def class_layout_nodes(body: list[Node]) -> list[Node]:
    layouts: list[Node] = []
    for top in body:
        layouts.append(top)
        if top.kind != "FUNCDEF":
            continue
        stmts: list[Node] = grp(top, "body:")
        for i in range(len(stmts)):
            st: Node = stmts[i]
            if st.kind == "CLASSDEF":
                local_class_check(st, top, body, i)
                if len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]):
                    LOCAL_DC_QUAL[head_args(st.head)] = head_args(top.head) + ".<locals>." + head_args(st.head)
                    DC_EXPANDED.append(head_args(st.head))
                    dc_expand_class(st)
                layouts.append(st)
    return layouts

def dc_init_node(st: Node, bs: list[Node]) -> Node:
    # 合成 __init__(self, f1: T1, ...) 体 = self.f1 = f1 ...（字段声明序）。
    # B12：字面量默认值字段的形参带默认值（stage0 cpp-final:src/typecheck/dataclass.cpp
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
            if not is_name_expr(tg):
                unsup("dataclass field target")
            fnames.append(head_args(tg.head))
            anns.append(grp(b, "annotation:")[0])
            vg: list[Node] = maybe_grp(b, "value:")
            if vg:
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
    seen_def: bool = False
    k2: int = 0
    while k2 < len(fnames):
        dv2: Node = defs[k2]
        if dv2.kind != "":
            seen_def = True
            fn.defaults.append(dv2)
        elif seen_def:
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
    if not body2:
        ps: Node = new_node("LEAF", "Pass")
        ps.line = st.line
        body2.append(ps)
    add_group(fn, "body:", body2)
    return fn

def dc_expand_class(st: Node) -> None:
    if len(st.kids) > 0:
        unsup("dataclass inheritance")
    bs: list[Node] = grp(st, "body:")
    has_init: bool = False
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF" and head_args(b.head) == "__init__":
            has_init = True
        j += 1
    if not has_init:
        bs.append(dc_init_node(st, bs))
    dc_expand_repr_eq(st, bs)
    # 装饰器已消解：prescan 的「class decorator」fail-closed 只保留给其它装饰器。
    st.dec_exprs = []
    st.decorators = []

DC_EXPANDED: list[str] = []


def dc_expand_module(body: list[Node]) -> None:
    LOCAL_DC_QUAL.clear()
    DC_EXPANDED.clear()
    # 只在模块确有 @dataclass 时消解 dataclasses from-import（避免把普通
    # from-import 的 fail-closed 放宽）；随后按声明序展开每个 @dataclass 类。
    if not dc_module_has_dataclass(body):
        return
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if dc_is_dc_import(st):
            # 修（fixedpoint）：stage0 对 `from dataclasses import dataclass`
            # 在 -O0 产物里无运行期符号（实测 asm 无 pyadamas$dataclasses 引用），
            # 编译期消解后直接移除该语句，避免自举 stage2 链接缺符号。
            body.pop(i)
            continue
        if st.kind == "CLASSDEF" and len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]):
            DC_EXPANDED.append(head_args(st.head))
            dc_expand_class(st)
        i += 1

# ── T-COV B05：多继承（基类解析 / MRO / 布局基类 / vtable 合并）──────────
# 本轮范围：多基类的布局前缀选择（MRO 里第一个有字段的基类，stage0
# 旧 C++ 布局记录已移除）、多基类方法查找表合并、vtable 槽合并（槽按方法名全局
# 分配，MRO 前者胜）、sealed 集合按 MRO 更新、类体非标准语句按 stage0 口径
# 降级为类定义点后的模块级语句。**未建模**：adjustor thunk（非布局基类带字段
# 会被 mi_check_layout 拒绝，绝不静默错值）与 super()（ASM 侧无 super.vcall
# 发射，遇到由其它路径 fail-closed）。
def cls_name_in(ns: list[str], nm: str) -> bool:
    return nm in ns

def mi_mro_has(ms: list[int], c: int) -> int:
    for item in ms:
        if item == c:
            return 1
    return 0

def cls_mro_build(ci: Cls) -> None:
    # C3 线性化（stage0 cpp-final:src/typecheck/classdef.cpp 的 c3_merge 逐条对应）：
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
    if not c3_merge(seqs, linear):
        unsup("cannot create a consistent method resolution order for class " + ci.name)
    ci.mro.append(ci.cid)
    k = 0
    while k < len(linear):
        ci.mro.append(linear[k])
        k += 1

def c3_merge(seqs: list[list[int]], out: list[int]) -> bool:
    # stage0 c3_merge：每轮取「某个序列的表头、且不出现在任何序列尾部」的类。
    # seqs 是可变副本（调用方已拷贝），本函数会原地弹出表头。
    while 1:
        any_left: bool = False
        i: int = 0
        while i < len(seqs):
            if len(seqs[i]) > 0:
                any_left = True
            i += 1
        if not any_left:
            return True
        picked: bool = False
        i = 0
        while i < len(seqs):
            if len(seqs[i]) == 0:
                i += 1
                continue
            cand: int = seqs[i][0]
            in_tail: bool = False
            j: int = 0
            while j < len(seqs):
                other: list[int] = seqs[j]
                k: int = 1
                while k < len(other):
                    if other[k] == cand:
                        in_tail = True
                        break
                    k += 1
                if in_tail:
                    break
                j += 1
            if in_tail:
                i += 1
                continue
            out.append(cand)
            j = 0
            while j < len(seqs):
                other = seqs[j]
                if len(other) > 0 and other[0] == cand:
                    other.pop(0)
                j += 1
            picked = True
            break
        if not picked:
            return False

def mi_scan_prefix(ci: Cls) -> None:
    # 隐式字段扫描前的继承字段名表（布局定稿前的近似前缀；按 MRO 序去重）。
    nf: list[str] = []
    nft: list[str] = []
    k: int = 1
    while k < len(ci.mro):
        bc: Cls = CLASSES[ci.mro[k]]
        j: int = 0
        while j < len(bc.fields):
            if not cls_name_in(nf, bc.fields[j]):
                nf.append(bc.fields[j])
                nft.append(bc.field_tys[j])
            j += 1
        j = 0
        while j < len(bc.imp_names):
            if not cls_name_in(nf, bc.imp_names[j]):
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
    # 布局基类 = MRO 里第一个**有字段**的基类（旧 C++ 布局记录已移除）。
    k: int = 1
    while k < len(ci.mro):
        if len(CLASSES[ci.mro[k]].fields) > 0:
            return ci.mro[k]
        k += 1
    return -1

def mi_finalize_layout(ci: Cls) -> None:
    # 布局定稿（基类已定稿、定义序）：[布局基类整块前缀] + [其它非前缀基类的
    # 完整字段块（声明序）] + 本类（显式+隐式）。记录非布局基类块起点。
    # 每个块用该基类的完整布局（含它自己的前缀/块），而不是只看 own_fields：
    # 这样基类的方法按自己的布局算偏移时，整块平移到本类后的相对偏移不变
    # （adjustor thunk 的 delta 才有意义）。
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
    # 非布局直接基类按声明序追加整块字段（同名先到先得 = Python 遮蔽语义）。
    bi: int = 0
    while bi < len(ci.bases):
        b: int = ci.bases[bi]
        if b != lb and b >= 0 and b < len(CLASSES):
            bc: Cls = CLASSES[b]
            start: int = len(nf)
            j: int = 0
            while j < len(bc.fields):
                if not cls_name_in(nf, bc.fields[j]):
                    nf.append(bc.fields[j])
                    nft.append(bc.field_tys[j])
                j += 1
            if len(nf) > start:
                ci.blk_cids.append(b)
                ci.blk_starts.append(start)
        bi += 1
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
    # 布局实体化后的 fail-closed 自检：非布局基类块必须从 0 之后开始、落在本类
    # 布局内，且各块起点严格递增（字段块按追加顺序物理排列，不允许重叠/越界）。
    prev: int = 0
    k: int = 0
    while k < len(ci.blk_cids):
        start: int = ci.blk_starts[k]
        if start <= prev or start >= len(ci.fields):
            unsup("multiple inheritance layout block out of range")
        prev = start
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
    # 类体里非「字段/方法/Pass」的语句按 stage0 class_lower 口径 = 类定义点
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
                ok: bool = False
                if b.kind == "FUNCDEF":
                    ok = True
                elif b.kind == "LEAF":
                    ok = True
                elif b.kind == "LABELED" and (b.head == "AnnAssign" or b.head == "Assign"):
                    ok = True
                # 类体裸字符串既不是字段，也不应移动到模块顶层求值。
                if ok:
                    keep.append(b)
                elif not (b.head == "ExprStmt" and len(b.kids) == 1 and
                          b.kids[0].kind == "LEAF" and cls_lit_ty(b.kids[0]) == IR_STR):
                    moved.append(b)
                j += 1
            if len(keep) != len(bs):
                while bs:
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

# ──用户类继承导入类（模块类）的构造：obj.new → 字段默认值 →
# vcall 基类 __init__（槽 = 导入方法槽，vtable_ext 指向定义模块实现）。
def gen_construct_modbase(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    obj: int = e_obj_new(m, f, ci)
    gen_field_defaults(m, f, ci, obj, env)
    if ci.init_slot < 0:
        return obj
    if ci.init_pm_row >= 0:
        row: int = ci.init_pm_row
        diag: str = "class " + ci.name + ".__init__"
        avs: list[int] = pymodcls_bind_args(m, f, env, n, PM_M_PTYS[row],
                                           PM_M_DEFS[row], PM_M_PNAMES[row], diag)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(avs):
            argv.append(avs[i])
            i += 1
        e_vcall(m, f, ci.init_slot, IR_NONE, argv)
        return obj
    mi: int = cls_lk_find(ci, "__init__")
    if not meth_simple(ci.init_meta) or needs_binding(m, n) == 1:
        meth_ctor_abi(m, f, env, n, ci, mi, obj)
        return obj
    if call_has_keywords(n) == 1:
        unsup("constructor keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(ci.init_ptys):
        unsup("constructor argument count mismatch: " + ci.name)
    argv2: list[int] = [obj]
    pins: list[int] = []
    i = 0
    while i < len(args):
        expw4: str = m.expect
        m.expect = ci.init_ptys[i]
        aty: str = ""
        av4: int = -1
        if ci.init_ptys[i] == "big":
            aty = "big"
            av4 = gen_big_value(m, f, env, args[i])
        elif dynamic_dict_literal(args[i], ci.init_ptys[i]):
            av4 = gen_dict_literal(m, f, env, args[i], ci.init_ptys[i])
            aty = ci.init_ptys[i]
        else:
            aty = expr_type(m, env, args[i])
            av4 = gen_expr(m, f, env, args[i])
        m.expect = expw4
        pin_argument(m, f, av4, pins)
        want: str = ci.init_ptys[i]
        if aty != want:
            if aty == "unknown" or want == "unknown" or (want == IR_FLOAT and (aty == IR_INT or aty == IR_BOOL)):
                av4 = coerce(m, f, av4, aty, want)
            elif not (aty == IR_BOOL and want == IR_INT):
                unsup("constructor argument type mismatch: " + ci.name)
        argv2.append(av4)
        i += 1
    if ci.init_fidx >= 0 and ci.lk_kinds[mi] != METHOD_DECORATED:
        e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv2)
    else:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv2)
    release_arguments(m, f, pins)
    return obj

# ── abc.ABC 空基类 / @abstractmethod（prescan_classes 的私有助手）──────
# `from abc import ABC` + `class X(ABC)`：ABC 是模块类（abc.py 的 `class ABC:
# pass`），无字段/无方法。身份口径：若 ABC 这个名字出现在**值位置**
# （isinstance(x, ABC) 等），内建模块类身份未建模 → fail-closed，不静默给错。
# 抽象方法按 stage0 cpp-final:src/typecheck/enum.cpp 口径：含未实现抽象方法的类在实例化点拒绝。
ABS_OWN: list[list[str]] = []
ABC_BASED: list[int] = []

def abs_reset() -> None:
    while len(ABS_OWN) > 0:
        ABS_OWN.pop()
    ABC_BASED.clear()

def abs_own_mark(ci: Cls, mn: str) -> None:
    while len(ABS_OWN) <= ci.cid:
        ABS_OWN.append([])
    j: int = 0
    while j < len(ABS_OWN[ci.cid]):
        if ABS_OWN[ci.cid][j] == mn:
            return
        j += 1
    ABS_OWN[ci.cid].append(mn)

def abs_own_has(cid: int, mn: str) -> int:
    if cid < 0 or cid >= len(ABS_OWN):
        return 0
    j: int = 0
    while j < len(ABS_OWN[cid]):
        if ABS_OWN[cid][j] == mn:
            return 1
        j += 1
    return 0

def abs_unimpl(ci: Cls) -> str:
    # MRO 前者胜：派生类里同名实现（抽象或普通）决定最终是否仍抽象。
    names: list[str] = []
    flags: list[int] = []
    k: int = 0
    while k < len(ci.mro):
        c: Cls = CLASSES[ci.mro[k]]
        j: int = 0
        while j < c.own_n:
            mn: str = c.methods[j]
            seen: bool = False
            p: int = 0
            while p < len(names):
                if names[p] == mn:
                    seen = True
                p += 1
            if not seen:
                names.append(mn)
                flags.append(abs_own_has(c.cid, mn))
            j += 1
        k += 1
    p = 0
    while p < len(flags):
        if flags[p] == 1:
            return names[p]
        p += 1
    return ""

def abs_dec_name(d: Node) -> str:
    # 装饰器节点 -> 名字（裸名 / 点号名 / 调用形态；其它返回 ""）。
    if is_name_expr(d):
        return head_args(d.head)
    if is_attribute_expr(d):
        return d.head[11:len(d.head) - 1]
    if d.kind == "CALL":
        fk: list[Node] = maybe_grp(d, "func:")
        if len(fk) == 1:
            return abs_dec_name(fk[0])
    return ""

def abs_decs_abstract(fn: Node) -> bool:
    decs: list[Node] = grp_all(fn, "decorator:")
    i: int = 0
    while i < len(decs):
        dn: str = abs_dec_name(decs[i])
        if (dn == "abstractmethod" or dn == "abstractclassmethod" or
                dn == "abstractstaticmethod"):
            return True
        i += 1
    return False

def abs_import_bind(body: list[Node], mod: str, member: str, bind: str) -> bool:
    # `from <mod> import <member> [as <bind>]`：labels 是原名，imp_names 是绑定名。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "LEAF" and st.head == "ImportFrom(" + mod + ")":
            j: int = 0
            while j < len(st.labels):
                nm: str = st.labels[j]
                bd: str = nm
                if j < len(st.imp_names):
                    bd = st.imp_names[j]
                if nm == member and bd == bind:
                    return True
                j += 1
        i += 1
    return False

def abs_base_mark(ci: Cls, bnm: str) -> None:
    # abc.ABC 是**空**基类（无字段/无方法/无 vtable 槽）：按标记基类处理，
    # 不新增 CLASSES 实体（canonical 的「源码类数 == lower 类数」闸门要求类表
    # 与源码 classdef 一一对应）。身份可观察处（值位置/实例化 ABC）已在 prescan
    # fail-closed，因此不静默改变类身份。
    ci.base_name = bnm
    while len(ABC_BASED) <= ci.cid:
        ABC_BASED.append(0)
    ABC_BASED[ci.cid] = 1

def abs_try_base(body: list[Node], ci: Cls, bnm: str) -> bool:
    # prescan 基类解析钩子：`class X(ABC)`（from abc import ABC）返回 1 并按空
    # 基类标记；其它名字返回 0（调用方保持原 fail-closed 报错）。ABC 出现在值
    # 位置时身份不可用本地 cid 表达 → 直接 unsup，不静默给错答案。
    if not abs_import_bind(body, "abc", "ABC", bnm):
        return False
    if cls_name_in(CLASS_TYS, bnm) or cls_find(bnm) >= 0:
        return False
    if cls_val_used_list(body, bnm) == 1:
        unsup("abc base used as value: " + bnm)
    abs_base_mark(ci, bnm)
    return True

def abs_check_ctors(body: list[Node]) -> None:
    # lk 表建好之后调用：含未实现抽象方法的类在直接构造点拒绝。
    i: int = 0
    while i < len(CLASSES):
        ci: Cls = CLASSES[i]
        am: str = abs_unimpl(ci)
        if am != "" and abs_ctor_used(body, ci.name):
            unsup("cannot instantiate abstract class " + ci.name +
                  " (abstract method " + am + " is not implemented)")
        i += 1

def abs_ctor_used(ns: list[Node], cname: str) -> bool:
    # 直接构造调用 `C(...)`（module/class/函数体里任意位置，递归全 AST）。
    i: int = 0
    while i < len(ns):
        n: Node = ns[i]
        if n.kind == "CALL":
            fk: list[Node] = maybe_grp(n, "func:")
            if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
                return True
        if len(n.dec_exprs) > 0 and abs_ctor_used(n.dec_exprs, cname):
            return True
        j: int = 0
        while j < len(n.groups):
            if abs_ctor_used(n.groups[j].kids, cname):
                return True
            j += 1
        if abs_ctor_used(n.kids, cname):
            return True
        i += 1
    return False

# ──多继承 adjustor thunk / 调用点 self 平移 ─────────────────────────
# 布局实体化后，非布局基类的字段块在子类布局里从 blk_starts[k] 开始。该基类
# 的方法体按**自己**的布局算 self.<字段> 偏移，所以：
#   * 直调（含显式 Base.m(obj) 与 sealed 直调）：调用点把 self += 8*块起点；
#   * 虚调用：vtable 槽里放一个 thunk（self += 8*块起点后直调真实实现）；
#   * super()：静态定位到非布局基类实现时同样在调用点平移后直调。
# delta 一律是「字段下标差」，字节数 = 8*下标差。
def mi_is_thunk_fidx(m: IrMod, fidx: int) -> bool:
    if fidx >= 0 and fidx < len(m.funcs) and m.funcs[fidx].mi_thunk == 1:
        return True
    return False

def mi_block_offset(cid: int, target: int) -> int:
    # target 的布局在 cid 的布局里从哪个字段下标开始？
    # 沿 cid 的 layout_base 链（前缀原偏移）+ 非布局基类块递归：基类的块里
    # 还可能嵌套它自己的非布局基类块（块起点相加）。-1 = 不在布局里。
    if cid < 0 or target < 0 or cid >= len(CLASSES) or target >= len(CLASSES):
        return -1
    if cid == target:
        return 0
    k: int = cid
    while k >= 0:
        # 沿 layout_base 链走到 target 本身就是「前缀原偏移 0」：递归处理
        # 「非布局基类自己的前缀祖先」时必须返回 0，才能把外层块起点加上去。
        if k == target:
            return 0
        ci: Cls = CLASSES[k]
        j: int = 0
        while j < len(ci.blk_cids):
            b: int = ci.blk_cids[j]
            start: int = ci.blk_starts[j]
            if b == target:
                return start
            if mi_mro_has(CLASSES[b].mro, target) == 1:
                sub: int = mi_block_offset(b, target)
                if sub >= 0:
                    return start + sub
            j += 1
        k = ci.layout_base_cid
    return -1

def mi_call_self_adjust(m: IrMod, f: IrFn, recv: int, recv_cid: int,
                        want_cid: int) -> int:
    # 直调前按接收者静态类与目标实现所属类的布局差平移 self。
    if recv < 0 or recv_cid < 0 or want_cid < 0 or recv_cid == want_cid:
        return recv
    off: int = mi_block_offset(recv_cid, want_cid)
    if off <= 0:
        return recv
    return e_bin(m, f, "add", recv, e_const_int(m, f, 8 * off))

def mi_thunk_reuse(ci: Cls, slot: int, target: int) -> int:
    # 单继承子类的布局前缀 = layout_base 的布局，前缀链上已装好的 thunk
    # delta 不变，可直接复用（目标实现也必须一致）。
    k: int = ci.layout_base_cid
    while k >= 0:
        kc: Cls = CLASSES[k]
        j: int = 0
        while j < len(kc.thunk_slots):
            if kc.thunk_slots[j] == slot and kc.thunk_targets[j] == target:
                return kc.thunk_fidxs[j]
            j += 1
        k = kc.layout_base_cid
    return -1

def mi_build_thunk(m: IrMod, target_fidx: int, delta: int,
                   bname: str, mname: str) -> int:
    # 合成转发函数：self += 8*delta 后直调 target（返回所有权原样透传）。
    # 标签沿用「<声明类>_<方法名>_<下标>」形态：asm 的继承槽归属校验按祖先类
    # 前缀识别它（thunk 真正属于该非布局基类），不会误算成本类方法。
    target: IrFn = m.funcs[target_fidx]
    fi: int = len(m.funcs)
    wf: IrFn = IrFn(fi, bname + "_" + mname + "_" + str(fi), target.ret)
    wf.mi_thunk = 1
    wf.mi_thunk_target = target_fidx
    m.funcs.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    i: int = 0
    while i < len(target.params):
        ty: str = target.param_ty[i]
        s: int = fn_slot_new(wf, ty)
        wf.slot_names[s] = target.slot_names[target.params[i]]
        wf.params.append(s)
        wf.param_ty.append(ty)
        i += 1
    emit_param_prolog(m, wf)
    args: list[int] = []
    i = 0
    while i < len(wf.params):
        args.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    if delta != 0 and len(args) > 0:
        args[0] = e_bin(m, wf, "add", args[0], e_const_int(m, wf, delta))
    rv: int = e_call_direct(m, wf, target_fidx, target.ret, args)
    e_return(m, wf, rv)
    return fi

def mi_install_thunks(m: IrMod, ci: Cls) -> None:
    # 收集本类布局前缀链上的非布局基类块（子类/单继承前缀复用同一批块）。
    blocks: list[int] = []
    k: int = ci.cid
    while k >= 0:
        kc: Cls = CLASSES[k]
        j: int = 0
        while j < len(kc.blk_cids):
            b: int = kc.blk_cids[j]
            if kc.blk_starts[j] > 0:
                seen: bool = False
                for item in blocks:
                    if item == b:
                        seen = True
                if not seen:
                    blocks.append(b)
            j += 1
        k = kc.layout_base_cid
    bi: int = 0
    while bi < len(blocks):
        b: int = blocks[bi]
        bc: Cls = CLASSES[b]
        i: int = 0
        while i < len(bc.lk_names):
            if bc.lk_kinds[i] == 0:
                owner: int = bc.lk_owner[i]
                oj: int = bc.lk_own[i]
                slot: int = bc.lk_slots[i]
                fidx: int = -1
                # 真实实现从**声明类**的 method_fidx 取（bc 的 vtable 槽可能已被
                # bc 自己的多继承 thunk 替换，不能拿它当目标）。
                if owner >= 0 and oj >= 0 and oj < len(CLASSES[owner].method_fidx):
                    fidx = CLASSES[owner].method_fidx[oj]
                if fidx >= 0 and slot >= 0 and slot < len(ci.vtable):
                    cur: int = ci.vtable[slot]
                    # 槽必须还是该基类的真实实现（没被更靠前的 MRO 类覆盖）；
                    # 已经是 thunk 的沿用祖先那份（单继承前缀 delta 不变）。
                    if cur == fidx and not mi_is_thunk_fidx(m, cur):
                        tgt: int = mi_block_offset(ci.cid, owner)
                        if tgt > 0:
                            use: int = mi_thunk_reuse(ci, slot, fidx)
                            if use < 0:
                                use = mi_build_thunk(m, fidx, 8 * tgt,
                                                     CLASSES[owner].name, bc.lk_names[i])
                            ci.vtable[slot] = use
                            ci.thunk_slots.append(slot)
                            ci.thunk_fidxs.append(use)
                            ci.thunk_targets.append(fidx)
            i += 1
        bi += 1

def mi_install_all_thunks(m: IrMod) -> None:
    # 类定义序 = 基类先于子类（prescan 的 layouts 顺序）：基类先装 thunk，
    # 单继承子类随后按布局前缀复用同一 fidx（不重复合成）。
    i: int = 0
    while i < len(CLASSES):
        ci: Cls = CLASSES[i]
        if len(ci.mro) > 1:
            mi_install_thunks(m, ci)
        i += 1
