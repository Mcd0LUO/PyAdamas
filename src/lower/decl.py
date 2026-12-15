# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl.py —— R50 新增段：lower_ir.py 尾段按原行序切出（顶层函数表/类声明辅助），
# 单文件 <=1200 行硬限；逻辑不变，纯文本切片。
# 顺序契约：lower_ir.py → lower_decl.py → lower_import.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def struct_find(nm: str) -> int:
    i: int = 0
    while i < len(STRUCTS):
        if STRUCTS[i] == nm:
            return i
        i += 1
    return -1

def c_kind_size(k: str) -> int:
    # C 标量种类的存储字节数（指针/64 位整数/float64 都是 8）。
    if k == "i" or k == "W" or k == "f" or k == "b":
        return 8
    if k == "d" or k == "u" or k == "F":
        return 4
    if k == "h" or k == "H":
        return 2
    if k == "x" or k == "X" or k == "B":
        return 1
    return -1

def c_kind_meta(k: str) -> list[int]:
    # 返回 [存储字节数, 自然对齐]；未知/未完成的嵌套 struct 返回 [-1, -1]。
    if k[0:1] == "T":
        si: int = struct_find(k[1:])
        if si < 0:
            return [-1, -1]
        return [ST_SIZE[si], ST_ALIGN[si]]
    if k[0:1] == "A":
        pf: int = k.find("_")
        if pf <= 1 or pf + 1 >= len(k):
            return [-1, -1]
        cnt: int = int(k[1:pf])
        em: list[int] = c_kind_meta(k[pf + 1:])
        if em[0] < 0 or cnt < 0:
            return [-1, -1]
        return [em[0] * cnt, em[1]]
    sz: int = c_kind_size(k)
    if sz < 0:
        return [-1, -1]
    return [sz, sz]

def struct_define_flags(nm: str, fnames: list[str], ftys: list[str],
                        fkinds: list[str], unionf: int, packedf: int) -> int:
    # 已有同名布局直接复用（C 前向声明/重复声明同口径）。布局失败（字段类型
    # 未完成或未知）回滚并返回 -1，调用方可延后重试。
    ex: int = struct_find(nm)
    if ex >= 0:
        return ex
    si: int = len(STRUCTS)
    s0: int = len(ST_F_NAMES)
    STRUCTS.append(nm)
    ST_SIZE.append(0)
    ST_ALIGN.append(1)
    ST_FIRST.append(s0)
    ST_N.append(0)
    ST_UNION.append(unionf)
    ST_PACKED.append(packedf)
    off: int = 0
    max_align: int = 1
    max_size: int = 0
    ok: int = 1
    i: int = 0
    while i < len(fnames):
        meta: list[int] = c_kind_meta(fkinds[i])
        sz: int = meta[0]
        al: int = meta[1]
        if sz < 0 or al <= 0:
            ok = 0
            break
        fo: int = 0
        if unionf == 0:
            if packedf == 1:
                fo = off
            else:
                fo = (off + al - 1) // al * al
        ST_F_NAMES.append(fnames[i])
        ST_F_TYS.append(ftys[i])
        ST_F_OFFS.append(fo)
        ST_F_SIZES.append(sz)
        ST_F_KINDS.append(fkinds[i])
        if al > max_align:
            max_align = al
        if unionf == 1:
            if sz > max_size:
                max_size = sz
            if sz > off:
                off = sz
        else:
            off = fo + sz
        i += 1
    if ok == 0:
        while len(ST_F_NAMES) > s0:
            ST_F_NAMES.pop()
            ST_F_TYS.pop()
            ST_F_OFFS.pop()
            ST_F_SIZES.pop()
            ST_F_KINDS.pop()
        STRUCTS.pop()
        ST_SIZE.pop()
        ST_ALIGN.pop()
        ST_FIRST.pop()
        ST_N.pop()
        ST_UNION.pop()
        ST_PACKED.pop()
        return -1
    total: int = off
    if unionf == 1:
        total = max_size
    if packedf == 0:
        total = (total + max_align - 1) // max_align * max_align
    ST_ALIGN[si] = 1 if packedf == 1 else max_align
    ST_SIZE[si] = total
    ST_N[si] = len(fnames)
    return si

def struct_define(nm: str, fnames: list[str], ftys: list[str],
                  fkinds: list[str]) -> int:
    return struct_define_flags(nm, fnames, ftys, fkinds, 0, 0)

def struct_size(nm: str) -> int:
    si: int = struct_find(nm)
    if si < 0:
        return -1
    return ST_SIZE[si]

def struct_field_idx(nm: str, attr: str) -> int:
    si: int = struct_find(nm)
    if si < 0:
        return -1
    i: int = ST_FIRST[si]
    while i < ST_FIRST[si] + ST_N[si]:
        if ST_F_NAMES[i] == attr:
            return i
        i += 1
    return -1

def struct_field_ty(nm: str, attr: str) -> str:
    gi: int = struct_field_idx(nm, attr)
    if gi < 0:
        unsup("struct '" + nm + "' has no field '" + attr + "'")
    return ST_F_TYS[gi]

def struct_field_kind(nm: str, attr: str) -> str:
    gi: int = struct_field_idx(nm, attr)
    if gi < 0:
        return ""
    return ST_F_KINDS[gi]

def struct_base_ty(t: str) -> str:
    # 值类型 struct / ptr[struct]（addr 的结果）都按同一 payload 访问字段。
    if t == "":
        return ""
    p: int = t.find(" | None")
    if p > 0:
        t = t[:p]
    if struct_find(t) >= 0:
        return t
    if t[0:4] == "ptr[" and t[len(t) - 1:len(t)] == "]":
        inner: str = t[4:len(t) - 1]
        if struct_find(inner) >= 0:
            return inner
    return ""

def struct_field_node_ty(n: Node) -> str:
    if n.kind != "LEAF" or n.head[0:5] != "Name(":
        return ""
    nm: str = head_args(n.head)
    if nm == "int" or nm == "float" or nm == "bool":
        return nm
    return ""

def struct_node_kind(ty: str) -> str:
    if ty == "int":
        return "i"
    if ty == "float":
        return "f"
    if ty == "bool":
        return "B"
    return ""

def struct_prescan_stmts(stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "STRUCTDEF":
            fnames: list[str] = []
            ftys: list[str] = []
            fkinds: list[str] = []
            ok: int = 1
            g: int = 0
            while g < len(st.groups):
                lab: str = st.groups[g].label
                if lab[0:6] == "field " and lab[len(lab) - 1:len(lab)] == ":":
                    if len(st.groups[g].kids) != 1:
                        ok = 0
                    else:
                        ft: str = struct_field_node_ty(st.groups[g].kids[0])
                        fk: str = struct_node_kind(ft)
                        if ft == "" or fk == "":
                            ok = 0
                        else:
                            fnames.append(lab[6:len(lab) - 1])
                            ftys.append(ft)
                            fkinds.append(fk)
                g += 1
            if ok == 1:
                struct_define(head_args(st.head), fnames, ftys, fkinds)
        else:
            g2: int = 0
            while g2 < len(st.groups):
                struct_prescan_stmts(st.groups[g2].kids)
                g2 += 1
            struct_prescan_stmts(st.kids)
            struct_prescan_stmts(st.elsebody)
        i += 1

def struct_prescan(body: list[Node]) -> None:
    struct_clear()
    struct_prescan_stmts(body)

def c_type_size(nm: str) -> int:
    if nm == "int" or nm == "int64" or nm == "i64" or nm == "long" or nm == "uint64" or nm == "u64" or nm == "ulong" or nm == "float" or nm == "f64" or nm == "float64" or nm == "double" or nm == "ptr":
        return 8
    if nm == "int32" or nm == "i32" or nm == "uint32" or nm == "u32" or nm == "float32" or nm == "f32":
        return 4
    if nm == "int16" or nm == "i16" or nm == "short" or nm == "uint16" or nm == "u16" or nm == "ushort":
        return 2
    if nm == "int8" or nm == "i8" or nm == "uint8" or nm == "u8" or nm == "uchar" or nm == "bool" or nm == "char":
        return 1
    return -1

def c_struct_attr_name(n: Node) -> str:
    # cimport 结构体类型在表达式里的名字：c.pair / abi.pair。
    if n.kind != "BIN" or n.head[0:11] != "Attribute(." or len(n.kids) != 1:
        return ""
    if n.kids[0].kind != "LEAF" or n.kids[0].head[0:5] != "Name(":
        return ""
    alias: str = head_args(n.kids[0].head)
    if cabi_is_alias(alias) == 0:
        return ""
    return n.head[11:len(n.head) - 1]

def sizeof_node_size(m: IrMod, env: Env, n: Node) -> int:
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nm: str = head_args(n.head)
        cs: int = c_type_size(nm)
        if cs >= 0:
            return cs
        ss: int = struct_size(nm)
        if ss >= 0:
            return ss
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(ptr)":
            return 8
    sa: str = c_struct_attr_name(n)
    if sa != "":
        ss2: int = struct_size(sa)
        if ss2 >= 0:
            return ss2
    t: str = ""
    t = expr_type(m, env, n)
    sb: str = struct_base_ty(t)
    if sb != "":
        return struct_size(sb)
    return -1

def struct_builtin_free(m: IrMod, env: Env, cnm: str) -> int:
    # 用户自己定义了同名函数/类/变量时按普通调用处理（stage0 同判据）。
    if fn_find(m, cnm) > 0 or cls_find(cnm) >= 0 or struct_find(cnm) >= 0:
        return 0
    if gfind(m, cnm) >= 0 or env.find(cnm) >= 0:
        return 0
    return 1

def sizeof_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup("sizeof() takes exactly one positional argument")
    sz: int = sizeof_node_size(m, env, args[0])
    if sz < 0:
        unsup("sizeof() expects a struct type or value")
    return e_const_int(m, f, sz)

def addr_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup("addr() takes exactly one positional argument")
    t: str = expr_type(m, env, args[0])
    sb: str = struct_base_ty(t)
    if sb == "" or t[0:4] == "ptr[":
        if t[0:4] == "ptr[":
            return gen_expr(m, f, env, args[0])
        unsup("addr() expects a struct value")
    v: int = gen_expr(m, f, env, args[0])
    return e_mov(m, f, v, "ptr[" + sb + "]")

def e_struct_field_get(m: IrMod, f: IrFn, base: int, off: int, sz: int,
                       ty: str, kind: str) -> int:
    # 聚合字段（嵌套 struct/数组）没有独立机器字：返回值是字段地址视图，
    # 后续字段/下标路径按同一 payload 指针继续访问（C 内联布局）。
    if kind[0:1] == "T" or kind[0:1] == "A":
        return fn_def(m, f, ty, "field.addr " + vs(base) + "+" + str(off))
    op: str = "field.get"
    if kind == "F":
        op = "field.get4f"
    elif kind == "u":
        op = "field.get4u"
    elif kind == "x":
        op = "field.get1s"
    elif kind == "h":
        op = "field.get2s"
    elif sz == 1:
        op = "field.get1"
    elif sz == 2:
        op = "field.get2"
    elif sz == 4:
        op = "field.get4"
    return fn_def(m, f, ty, op + " " + vs(base) + "+" + str(off))

def e_struct_field_set(m: IrMod, f: IrFn, base: int, off: int, sz: int,
                       v: int, kind: str) -> None:
    if kind[0:1] == "T" or kind[0:1] == "A":
        unsup("assignment to aggregate struct field")
    op: str = "field.set"
    if kind == "F":
        op = "field.set4f"
    elif sz == 1:
        op = "field.set1"
    elif sz == 2:
        op = "field.set2"
    elif sz == 4:
        op = "field.set4"
    fn_emit(m, f, op, op + " " + vs(base) + "+" + str(off) + " = " + vs(v))

def struct_construct(m: IrMod, f: IrFn, env: Env, n: Node, nm: str) -> int:
    si: int = struct_find(nm)
    if si < 0:
        unsup("unknown struct " + nm)
    if call_has_keywords(n) == 1:
        unsup("struct constructor keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    obj: int = fn_def(m, f, nm, "struct.new " + str(ST_SIZE[si]))
    rc_temp_push(m, f, obj)
    nf: int = ST_N[si]
    i: int = 0
    while i < len(args) and i < nf:
        fi: int = ST_FIRST[si] + i
        at: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        av = coerce(m, f, av, at, ST_F_TYS[fi])
        e_struct_field_set(m, f, obj, ST_F_OFFS[fi], ST_F_SIZES[fi], av,
                           ST_F_KINDS[fi])
        i += 1
    while i < len(args):
        gen_expr(m, f, env, args[i])
        i += 1
    return obj


def ret_ty(n: Node) -> str:
    rg: list[Node] = maybe_grp(n, "returns:")
    if len(rg) == 0:
        return IR_NONE
    return ann_ty(rg[0])


def arg_pos_params(n: Node) -> list[str]:
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            names.append(a.name)
        elif a.kind == "kwonly":
            unsup("keyword-only parameter" + a.name)
        else:
            unsup("*args/**kwargs parameter" + a.name)
        i += 1
    return names
def arg_pos_types(n: Node) -> list[str]:
    # R57 T-COV covinf：缺注解记 ""（推断期回填；旧路径收到 "" 时由调用方
    # fail-closed）。已注解形态照旧 ann_ty（未建模形态抛错）。
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            tys.append(inf_ann_safe(a.ann))
        i += 1
    return tys


def abi_param_names(n: Node) -> list[str]:
    # R62 T-COV B12：完整 ABI 形参名序列 = posonly/arg、kwonly、*args、**kwargs
    #（stage0 lower.cpp add_param 顺序；函数体里它们都是普通槽）。
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if (a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly" or
                a.kind == "vararg" or a.kind == "kwarg"):
            names.append(a.name)
        i += 1
    return names


def abi_param_types(n: Node, nm: str) -> list[str]:
    # R62 T-COV B12：ABI 形参类型（缺注解记 ""，推断期回填）：*args 的槽是
    # list[T]、**kwargs 的槽是 dict[str, T]（stage0 lower.cpp add_param 口径）。
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            tys.append(inf_ann_safe(a.ann))
        elif a.kind == "vararg":
            t: str = inf_ann_safe(a.ann)
            if t == "":
                t = "unknown"
            tys.append("list[" + t + "]")
        elif a.kind == "kwarg":
            t = inf_ann_safe(a.ann)
            if t == "":
                t = "unknown"
            tys.append("dict[str, " + t + "]")
        i += 1
    return tys


def abi_param_meta(n: Node) -> list[int]:
    # R62 T-COV B12：[npos, nkwonly, has_vararg, has_kwarg, 每个 pos/kwonly
    # 形参的默认值标记 0/1 ...]。默认值标记顺序与 fn_pnames 的前 npos+nkw 项一致。
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            npos += 1
        elif a.kind == "kwonly":
            nkw += 1
        elif a.kind == "vararg":
            hv = 1
        elif a.kind == "kwarg":
            hk = 1
        i += 1
    out: list[int] = [npos, nkw, hv, hk]
    # labels 与 args_info 同序（'posd'/'kwd' 表默认值）。
    i = 0
    while i < len(n.args_info):
        a = n.args_info[i]
        kind: str = ""
        if i < len(n.labels):
            kind = n.labels[i]
        if a.kind == "posonly" or a.kind == "arg":
            out.append(1 if kind == "posd" else 0)
        elif a.kind == "kwonly":
            out.append(1 if kind == "kwd" else 0)
        i += 1
    return out


def fn_meta(m: IrMod, fi: int) -> list[int]:
    # R62 T-COV B12：函数 ABI 形参边界元信息（[npos, nkw, has_vararg, has_kwarg,
    # 默认值标记...]），按 fn_nodes 现算（不占 IrMod 字段）。
    # Synthesized lambda definitions lack positional/keyword default labels.
    if m.legacy_canonical == 0 and m.fn_names[fi - 1][0:18] == "__pyadamas$lambda_":
        return meth_meta(m.fn_nodes[fi - 1], 1)
    return abi_param_meta(m.fn_nodes[fi - 1])


def fn_pnames_of(m: IrMod, fi: int) -> list[str]:
    # R62 T-COV B12：函数 ABI 形参名（按 fn_nodes 现算，不占 IrMod 字段）。
    return abi_param_names(m.fn_nodes[fi - 1])
# ── 顶层函数表 ──────────────────────────────────────────────────────
def fn_index_update(m: IrMod) -> None:
    # fn_names is append-only. Preserve one-based first occurrence and duplicates.
    while m.fn_indexed < len(m.fn_names):
        nm: str = m.fn_names[m.fn_indexed]
        m.fn_indexed += 1
        count: int = m.fn_counts.get(nm, 0)
        if count == 0:
            m.fn_first[nm] = m.fn_indexed
        m.fn_counts[nm] = count + 1


def fn_find(m: IrMod, name: str) -> int:
    fn_index_update(m)
    return m.fn_first.get(name, -1)


def fn_name_count(m: IrMod, name: str) -> int:
    fn_index_update(m)
    return m.fn_counts.get(name, 0)


def fn_find_at(m: IrMod, name: str, idx: int) -> int:
    i: int = fn_find(m, name) - 1
    if i < 0:
        return -1
    while i < len(m.fn_names):
        if m.fn_names[i] == name and m.fn_expected[i] == idx:
            return i + 1
        i += 1
    return -1


# R89：precompute 期的嵌套 def 父函数表（与 m.fn_names 同序；0 = 模块级）。
# 生成器元素类型推导要用外层作用域（被捕获的形参/循环变量）的类型：66_genexpr
# 的 `sum(x * n for x in range(3))` 里 n 是外层 outer 的形参，推导 Y 时若看不到
# 父环境就会退化成 generator[unknown]。
PRECOMP_PARENT: list[int] = []
PRECOMP_CUR: list[int] = [0]


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    # R56 T-COV-2：函数下标按 stage0 lower 的**编译顺序**分配（def 语句出现序 +
    # 函数体 DFS 先序）。嵌套 def 也要登记（stage0 在函数体降级到该语句时
    # 编译并 append mod_.funcs），否则 f2 起的下标全部错位。
    m.fn_scan_count = 1  # f0 = __pa_main
    # R89：父函数表按模块生命周期重置（与 fn_names 同序重建）。
    while len(PRECOMP_PARENT) > 0:
        PRECOMP_PARENT.pop()
    PRECOMP_CUR[0] = 0
    # R86：装饰器重绑定名单（`f = d(f)`）按模块生命周期重置并登记。
    decor_rebound_reset()
    fnval_def_reset()
    decor_value_ty_reset()
    # R89：@contextmanager 重绑定表按模块生命周期重置（与 fn_names 同序）。
    cm_reset()
    precompute_stmts(m, body, 1)
    # 函数下标就位后再登记（需要 fn_find 判别"这个名字是函数"）。
    decor_rebound_scan_list(m, body)


def precompute_stmts(m: IrMod, stmts: list[Node], top: int) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "CLASSDEF":
            ci: int = cls_find(head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            # R55 cover2：平自定义异常类不生成方法/ctor 包装（stage0 早退分支），
            # 函数下标不占位；普通类 = 自有方法 + ctor 包装（继承方法不重编）。
            # R56 T-COV-2：类方法整块占下标；方法体里的嵌套 def 未建模。
            if CLASSES[ci].is_exc == 0:
                # R73 B12：方法体里的嵌套 def/lambda 也要按**编译序**占槽：
                # stage0 降级类体时逐个编译方法（async/生成器 = 2 槽），方法体
                # 里遇到的 def/lambda 就地 append mod_.funcs（实测 f1 init、
                # f2 lambda、f3 run、f4 ctor wrapper）。这里按同一顺序交错
                # 扫描方法体，再补 ctor 包装的 1 槽。
                mi_c: int = 0
                while mi_c < len(CLASSES[ci].methods):
                    if (method_is_async(CLASSES[ci], mi_c) == 1 or
                            CLASSES[ci].method_gen[mi_c] == 1):
                        m.fn_scan_count += 2
                    else:
                        m.fn_scan_count += 1
                        precompute_stmts(
                            m, grp(CLASSES[ci].method_defs[mi_c], "body:"), 0)
                    # R89：自定义装饰器方法多一个转发 trampoline 函数槽。
                    if CLASSES[ci].method_kinds[mi_c] == 9:
                        m.fn_scan_count += 1
                    mi_c += 1
                m.fn_scan_count += 1
            elif CLASSES[ci].rich == 1:
                # R57 R-COV：富异常编方法但无 ctor 包装（stage0 class_lower 的
                # rich 分支不 compile_ctor_wrapper）。
                # Imported rich exceptions export the same constructor ABI as module classes.
                if m.identity.entry == 0:
                    m.fn_scan_count += 1
                m.fn_scan_count += ci_fn_slots(CLASSES[ci])
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            # R62 T-COV B12：完整 ABI 形参面（pos/kwonly/*args/**kwargs）。
            names: list[str] = abi_param_names(st)
            ptypes: list[str] = abi_param_types(st, nm)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            pmeta: list[int] = abi_param_meta(st)
            _check_func_stream(m, st)
            # 协程占两个函数槽：先登记 resume 与创建包装，再预分配合成生成器。
            asy0: int = 0
            if st.head.find(" async") >= 0:
                asy0 = 1
            rtx0: str = inf_ret_or_empty(st)
            if asy0 == 1:
                body0: list[Node] = grp(st, "body:")
                if rtx0 == "" and cov_has_yield_block(body0) == 0:
                    if async_ret_missing_none(body0) == 1:
                        # 无返回注解且没有带值 return：stage0 推断为 None。
                        rtx0 = IR_NONE
                    else:
                        # 未注解/裸容器注解：按带值 return 的 join 推断。
                        rtx0 = async_infer_ret(m, st, body0)
                        if rtx0 == "":
                            # R89：嵌套 async def（装饰器工厂里的 async wrapper）
                            # 在推断期看不到外层自由名（闭包环境未建立）→ 无法从
                            # return 表达式定型；按 unknown 交接（协程结果按机器字
                            # 传递，值面由运行期标签处理）。
                            if top == 0:
                                rtx0 = "unknown"
                            else:
                                async_unsup()
                rtx0 = async_ret_fill(rtx0)
                # R80 asyncgen：体内有 yield → 异步生成器（返回 asyncgen[Y]，
                # stage0 info->ret = mk_async_generator(Y)，frame_kind=2）；
                # 否则是按注解的协程 coroutine[元素类型]。
                agd0: list[str] = agen_detect(m, st, top, rtx0)
                if len(agd0) > 0:
                    rtx0 = agd0[0]
                else:
                    if rtx0 == "":
                        async_unsup()
                    rtx0 = "coroutine[" + rtx0 + "]"
            # R59 T-COV B08：生成器与协程一样占两个函数槽（stage0
            # compile_suspendable_function 先 add_func(label+"$resume")、再
            # add_func(label)）。fn_rets 存 generator[Y]（Y = 返回注解里
            # Generator[Y, ...] 的 Y）；未命中生成器子集时保持普通函数路径，
            # 由 yield 降级处按既有文本 fail-closed（corpus B08 归桶不变）。
            gen0: int = 0
            genp0: int = 0
            if asy0 == 0:
                gd0: list[str] = gen_detect(m, st, top, rtx0)
                if len(gd0) > 0:
                    gen0 = 1
                    rtx0 = gd0[0]
                    genp0 = int(gd0[1])
            if cm_dec_ok(st) == 1:
                # @contextmanager 只接受生成器函数（stage0 语义：生成器 + 包装类）。
                if asy0 == 1 or gen0 == 0:
                    unsup("@contextmanager requires a generator function: " + nm)
                # 下标空间是 fn_names（1-based；fn_scan_count 额外含生成器/协程
                # 的 resume 槽偏移，不能直接用）。
                cm_func_add(len(m.fn_names) + 1, nm)
            m.fn_names.append(nm)
            m.fn_params.append(ptypes)
            m.fn_rets.append(rtx0)
            m.fn_call_rets.append(rtx0)
            m.fn_ret_null.append(0)
            m.fn_expected.append(m.fn_scan_count)
            # fn_async = 双函数槽偏移（协程/生成器都为 1）；fn_gen = 种类标记。
            m.fn_async.append(asy0 + gen0)
            m.fn_gen.append(gen0)
            m.fn_gen_pending.append(genp0)
            m.fn_nodes.append(st)
            m.fn_lines.append(st.line)
            PRECOMP_PARENT.append(PRECOMP_CUR[0])
            if asy0 == 1 or gen0 == 1:
                m.fn_scan_count += 2
            else:
                m.fn_scan_count += 1
            # R89：生成器函数体也在 def 编译期（stage0
            # compile_suspendable_function -> stmts(f.body)）编译，体里的嵌套
            # def/lambda/生成器表达式同样按编译序 append mod_.funcs；此前只在
            # 非生成器时下钻，推导式里合成的 __pyadamas$lambda_N / 内层
            # __pyadamas$gen_N 漏登记，降级到调用点直接 fail-closed。
            # 协程同理（含 async genexpr 合成的局部创建函数）。
            cur_save: int = PRECOMP_CUR[0]
            PRECOMP_CUR[0] = len(m.fn_names)
            precompute_stmts(m, grp(st, "body:"), 0)
            PRECOMP_CUR[0] = cur_save
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:" or st.groups[j].label == "orelse:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        elif k == "WHILE":
            precompute_stmts(m, grp(st, "body:"), top)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                precompute_stmts(m, og, top)
        elif k == "FOR":
            precompute_stmts(m, grp(st, "body:"), top)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                precompute_stmts(m, og2, top)
        elif k == "TRY":
            precompute_stmts(m, grp(st, "body:"), top)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab[0:7] == "except " or lab == "finally:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
            precompute_stmts(m, st.elsebody, top)
        elif k == "WITH":
            j = 0
            while j < len(st.groups):
                precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        i += 1


# ── R56 covunk：裸 list 注解的洞填充（stage0 typecheck fill_holes_recursive 窄子集）──
# 语料里的「def f(xs: list)」/「def f() -> list」在 stage0 是「洞」：形参洞由
# 调用点实参类型单类型收敛（多类型退化成 list[unknown]，保住容器外壳），返回洞
# 由函数体 return 表达式定型。lower 是注解驱动的，此前一律停在 list[unknown]，
# IR 因此与 stage0 不逐字节。这里只建模可证明的窄子集，任何不确定形态保持
# list[unknown]（fail-closed，不猜类型）。
def hole_ann_safe(n: Node) -> str:
    # 只做「已建模注解」的安全解码：未建模形态返回 ""（不抛异常）。
    try:
        return ann_ty(n)
    except ValueError:
        return ""


def hole_is_bare_list(n: Node) -> int:
    if n.kind == "LEAF" and (n.head == "Name(list)" or n.head == "Name(List)"):
        return 1
    return 0


def hole_expr_ty(m: IrMod, env: Env, e: Node) -> str:
    # 洞填充用的极窄表达式定型：Name（窄环境里）/ 同构 list 字面量 / sorted(list)。
    if e.kind == "LEAF" and e.head[0:5] == "Name(":
        nm: str = head_args(e.head)
        if env.find(nm) >= 0:
            return env.get(nm)
        return ""
    if e.kind == "SEQ" and e.head == "List":
        if len(e.kids) == 0:
            return ""
        et0: str = hole_expr_ty(m, env, e.kids[0])
        if et0 == "" or ty_is_list_ty(et0) == 1:
            return ""
        i: int = 1
        while i < len(e.kids):
            if hole_expr_ty(m, env, e.kids[i]) != et0:
                return ""
            i += 1
        return "list[" + et0 + "]"
    if e.kind == "CALL":
        fk: list[Node] = maybe_grp(e, "func:")
        args: list[Node] = maybe_grp(e, "args:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cn: str = head_args(fk[0].head)
            if cn == "sorted" and len(args) == 1:
                at: str = hole_expr_ty(m, env, args[0])
                if ty_is_list_ty(at) == 1:
                    return at
            # R57 T-COV：返回表达式是「唯一同名、已注解函数的直接调用」时，洞由
            # 被调函数的返回类型定型（stage0 fill_holes_recursive 取 call 结果类型；
            # tests/run/vect_stride_scatter.py 的 `-> list` 返回 stride_const 的 list[int]）。
            # 被调返回含 unknown / 非 list 时不猜（保持 fail-closed）。
            if fn_name_count(m, cn) == 1:
                fi: int = fn_find(m, cn)
                if fi > 0 and len(args) == len(m.fn_params[fi - 1]):
                    rt: str = m.fn_rets[fi - 1]
                    if ty_is_list_ty(rt) == 1 and rt.find("unknown") < 0:
                        return rt
    return ""


def hole_infer_locals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 线性收集显式注解绑定的局部类型（覆盖「xs: list[int] = []」形态）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                at: str = hole_ann_safe(grp(st, "annotation:")[0])
                if at != "":
                    env.set(head_args(tg[0].head), at)
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    hole_infer_locals(m, env, st.groups[j].kids)
                j += 1
            if k == "TRY":
                hole_infer_locals(m, env, st.elsebody)
        i += 1


def hole_scan_returns(m: IrMod, env: Env, stmts: list[Node], out: list[str], deep: int) -> None:
    # 收集函数体里所有 return 表达式的证据类型（递归进入嵌套块，跳过嵌套函数/类）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "BIN" and st.head == "Return":
            if len(st.kids) == 1:
                out.append(hole_expr_ty_deep(m, env, st.kids[0]) if deep == 1 else hole_expr_ty(m, env, st.kids[0]))
            else:
                out.append("")
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or lab == "finally:":
                    hole_scan_returns(m, env, st.groups[j].kids, out, deep)
                j += 1
            if k == "TRY":
                hole_scan_returns(m, env, st.elsebody, out, deep)
        i += 1


def hole_walk_calls_coll(m: IrMod, env: Env, n: Node, fidx: list[int],
                         hpos: list[int], hty: list[str]) -> None:
    # 在模块级语句树里收集「裸 list 形参洞」的调用点实参窄类型。
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            fi: int = fn_find(m, head_args(fk[0].head))
            if fi > 0:
                ai: int = 0
                while ai < len(args):
                    fidx.append(fi - 1)
                    hpos.append(ai)
                    hty.append(hole_expr_ty(m, env, args[ai]))
                    ai += 1
    i: int = 0
    while i < len(n.kids):
        hole_walk_calls_coll(m, env, n.kids[i], fidx, hpos, hty)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            hole_walk_calls_coll(m, env, gk[ii], fidx, hpos, hty)
            ii += 1
        j += 1


def hole_list_replace(xs: list[str], pos: int, val: str) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(xs):
        if i == pos:
            out.append(val)
        else:
            out.append(xs[i])
        i += 1
    return out


# ── R61 T-COV B15：局部空容器字面量的类型洞回填（stage0 fill_hole 窄子集）──
# stage0 typecheck 里 "x = []" 的类型是 list[洞]（不是 list[int]）：洞由后续
# 使用点证据（x.append/extend/insert 的元素类型）按 merge_elem/fill_hole 填上，
# 函数返回的裸 list 注解洞也随之定型。此前局部空 list 一律按 list[int] 降级，
# 于是 "xs = []; xs.append('s')" 在 append 处报 "append value type"（B15 容器族
# 最大子族）。这里只建模可证明的窄子集：该名字的**所有**绑定都是空 list 字面量、
# 且 append 证据单类型收敛；证据缺失/冲突/unknown 时保持原默认（fail-closed）。
def loc_hole_is_empty_list(lit: Node) -> int:
    if lit.kind == "SEQ" and lit.head == "List" and len(lit.kids) == 0:
        return 1
    return 0


def loc_hole_mark_targets(tg: Node, dirty: list[str]) -> None:
    # 绑定目标：Name / 解包元组里的名字 → dirty；下标/属性目标只是写元素，
    # 不重绑基名（元素写另行当证据，见 loc_hole_sub_evidence）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        if idx_in_list(nm, dirty) < 0:
            dirty.append(nm)
        return
    if tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
        i: int = 0
        while i < len(tg.kids):
            loc_hole_mark_targets(tg.kids[i], dirty)
            i += 1


def loc_hole_sub_evidence(m: IrMod, env: Env, st: Node, cand: list[str],
                          evs: list[str]) -> None:
    # 下标写证据 x[i] = <expr>：元素类型由值定型（stage0 merge_elem 同口径）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if vt == "" or vt == "unknown":
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                base: Node = tg.kids[0]
                if base.kind == "LEAF" and base.head[0:5] == "Name(":
                    ci: int = idx_in_list(head_args(base.head), cand)
                    if ci >= 0:
                        # R74 P0：切片赋值 a[l:r] = <list> 的元素证据 = 右值
                        # list 的元素类型（stage0 merge_elem(ot->sub[0], value->sub[0])
                        # 口径）；把整个 list 类型当元素证据会污染成 unknown。
                        ix: Node = tg.kids[1]
                        et: str = vt
                        if ix.kind == "LABELED" and ix.head == "Slice":
                            et = ""
                            if vt[0:5] == "list[" and vt[5:len(vt) - 1] != "unknown":
                                et = vt[5:len(vt) - 1]
                        loc_hole_join_ev(evs, ci, et)
        j += 1


def loc_hole_mark(stmts: list[Node], cand: list[str], dirty: list[str]) -> None:
    # 收集「只被空 list 字面量赋值」的局部名字；其它任何绑定（含解包目标/
    # 下标/属性写/for 目标/注解绑定）都记 dirty 排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h[0:10] == "AugAssign(":
                vals: list[Node] = maybe_grp(st, "value:")
                ntg: int = 0
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        ntg += 1
                    j += 1
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        if (h == "Assign" and len(vals) == 1 and ntg == 1 and
                                tg.kind == "LEAF" and tg.head[0:5] == "Name(" and
                                loc_hole_is_empty_list(vals[0]) == 1):
                            nm: str = head_args(tg.head)
                            if idx_in_list(nm, dirty) < 0 and idx_in_list(nm, cand) < 0:
                                cand.append(nm)
                        else:
                            if (tg.kind == "LEAF" and tg.head[0:5] == "Name(" and
                                    idx_in_list(head_args(tg.head), cand) >= 0):
                                j += 1
                                continue
                            loc_hole_mark_targets(tg, dirty)
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        loc_hole_mark_targets(st.groups[j].kids[0], dirty)
                    j += 1
        elif k == "FOR":
            loc_hole_mark_targets(grp(st, "target:")[0], dirty)
            loc_hole_mark(grp(st, "body:"), cand, dirty)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                loc_hole_mark(og, cand, dirty)
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    loc_hole_mark(st.groups[j2].kids, cand, dirty)
                j2 += 1
            if k == "TRY":
                loc_hole_mark(st.elsebody, cand, dirty)
        i += 1


def loc_hole_assign_ty(m: IrMod, env: Env, st: Node) -> None:
    # 证据扫描的顺序前置绑定：简单赋值 x = <expr> 的名字类型（不覆盖已有）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                nm: str = head_args(tg.head)
                if env.find(nm) < 0:
                    if loc_hole_is_empty_list(vals[0]) == 1:
                        env.set(nm, "list[unknown]")
                    else:
                        vt: str = inf_ty_safe(m, env, vals[0])
                        if vt != "":
                            env.set(nm, vt)
        j += 1


def loc_hole_join_ev(evs: list[str], ci: int, et: str) -> None:
    # 证据 join：类型冲突时 stage0 的 open 容器会扩宽成 unknown（merge_elem
    # 的 widen_slot），这里同口径记为 unknown（list[unknown]）；未知证据忽略。
    if et == "" or et == "unknown":
        return
    if evs[ci] == "unknown":
        return
    jt: str = inf_join(evs[ci], et)
    if jt == "":
        evs[ci] = "unknown"
        return
    evs[ci] = jt


def loc_hole_apply(env: Env, cand: list[str], evs: list[str]) -> None:
    # 逐步把已收敛的证据写回证据环境（stage0 typecheck 是原地填洞，后续
    # 语句能看见已填好的元素类型）。
    i: int = 0
    while i < len(cand):
        et: str = evs[i]
        if et != "":
            env.set(cand[i], "list[" + et + "]")
        i += 1


def loc_hole_evidence(m: IrMod, env: Env, n: Node, cand: list[str],
                      evs: list[str]) -> None:
    # 容器洞的使用点证据：recv.append(x) / recv.insert(i, x) / recv.extend(list[T])。
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head[0:11] == "Attribute(.":
            recv: Node = fk[0].kids[0]
            if recv.kind == "LEAF" and recv.head[0:5] == "Name(":
                ci: int = idx_in_list(head_args(recv.head), cand)
                if ci >= 0:
                    attr: str = method_attr_name(fk[0])
                    et: str = ""
                    if attr == "append" and len(args) == 1:
                        et = inf_ty_safe(m, env, args[0])
                    elif attr == "insert" and len(args) == 2:
                        et = inf_ty_safe(m, env, args[1])
                    elif attr == "extend" and len(args) == 1:
                        at: str = inf_ty_safe(m, env, args[0])
                        if at[0:5] == "list[" and at[5:len(at) - 1] != "unknown":
                            et = at[5:len(at) - 1]
                    loc_hole_join_ev(evs, ci, et)
    i: int = 0
    while i < len(n.kids):
        loc_hole_evidence(m, env, n.kids[i], cand, evs)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            loc_hole_evidence(m, env, gk[ii], cand, evs)
            ii += 1
        j += 1


def loc_hole_for_bind(m: IrMod, env: Env, st: Node) -> None:
    # for 目标（单名）的元素类型，供证据表达式里的循环变量定型。
    tg: list[Node] = maybe_grp(st, "target:")
    ig: list[Node] = maybe_grp(st, "iter:")
    if len(tg) != 1 or len(ig) != 1:
        return
    if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
        return
    nm: str = head_args(tg[0].head)
    # A new async loop may reuse an earlier, differently typed target.
    if st.head == "For async" and env_ann_has(env, nm) == 0:
        src_async: str = inf_ty_safe(m, env, ig[0])
        if ty_is_asyncgen(src_async) == 1:
            env.set(nm, asyncgen_inner(src_async))
            return
    if env.find(nm) >= 0:
        return
    isr: int = 0
    if ig[0].kind == "CALL":
        rf: list[Node] = maybe_grp(ig[0], "func:")
        if len(rf) == 1 and rf[0].kind == "LEAF" and rf[0].head == "Name(range)":
            isr = 1
    if isr == 1:
        env.set(nm, IR_INT)
        return
    ety: str = inf_iter_elem_ty(inf_ty_safe(m, env, ig[0]))
    if ety != "" and ety != "unknown":
        env.set(nm, ety)


def loc_hole_rebind(m: IrMod, env: Env, st: Node, cand: list[str],
                    evs: list[str], bad: list[int]) -> None:
    # 候选名的非空字面量重绑定：RHS 是 list[T] 时把 T 当证据；否则记 bad
    # （stage0 的赋值/调用点洞填充只在我们能证明的单类型情形建模）。
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    tg: list[Node] = maybe_grp(st, "target:")
    if len(tg) != 1:
        return
    t0: Node = tg[0]
    if t0.kind != "LEAF" or t0.head[0:5] != "Name(":
        return
    ci: int = idx_in_list(head_args(t0.head), cand)
    if ci < 0:
        return
    if loc_hole_is_empty_list(vals[0]) == 1:
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if vt[0:5] != "list[" or vt[5:len(vt) - 1] == "unknown" or vt == "":
        # 非 list 重绑定（如 junk = None）：stage0 局部槽类型保持首次绑定，
        # 不改变洞的元素类型，也不是负面证据。
        return
    loc_hole_join_ev(evs, ci, vt[5:len(vt) - 1])
    if evs[ci] == "unknown":
        bad[ci] = 1


def loc_hole_ev_stmts(m: IrMod, env: Env, stmts: list[Node], cand: list[str],
                      evs: list[str], bad: list[int]) -> None:
    # 按语句顺序：先绑定简单赋值/for 目标的窄类型，再收集本语句的 append 证据，
    # 最后递归进嵌套块（跳过嵌套 def/class 的作用域）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "LABELED":
            if st.head == "Assign":
                loc_hole_rebind(m, env, st, cand, evs, bad)
                loc_hole_assign_ty(m, env, st)
                loc_hole_sub_evidence(m, env, st, cand, evs)
            loc_hole_evidence(m, env, st, cand, evs)
        elif k == "FOR":
            loc_hole_for_bind(m, env, st)
            loc_hole_evidence(m, env, grp(st, "target:")[0], cand, evs)
            loc_hole_evidence(m, env, grp(st, "iter:")[0], cand, evs)
            loc_hole_ev_stmts(m, env, grp(st, "body:"), cand, evs, bad)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                loc_hole_ev_stmts(m, env, og, cand, evs, bad)
        elif k == "IF" or k == "WHILE" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    loc_hole_ev_stmts(m, env, st.groups[j].kids, cand, evs, bad)
                else:
                    loc_hole_evidence(m, env, st.groups[j].kids[0], cand, evs)
                j += 1
            if k == "TRY":
                loc_hole_ev_stmts(m, env, st.elsebody, cand, evs, bad)
        else:
            loc_hole_evidence(m, env, st, cand, evs)
        loc_hole_apply(env, cand, evs)
        i += 1


def refine_empty_locals(m: IrMod, env: Env, stmts: list[Node], skip: list[str]) -> None:
    # R73 P0：函数体显式标注名预扫（for 目标重绑定保持声明类型）。
    ann_scan_locals(stmts, env)
    # 局部空 list 洞按 append 证据回填（无证据/冲突/unknown 保持原默认）。
    cand: list[str] = []
    dirty: list[str] = []
    loc_hole_mark(stmts, cand, dirty)
    if len(cand) == 0:
        return
    keep: list[str] = []
    i: int = 0
    while i < len(cand):
        nm: str = cand[i]
        ok: int = 1
        if idx_in_list(nm, dirty) >= 0 or idx_in_list(nm, skip) >= 0:
            ok = 0
        vi: int = env.find(nm)
        if vi >= 0 and env.get(nm) != "list[unknown]":
            ok = 0
        if ok == 1:
            keep.append(nm)
        i += 1
    if len(keep) == 0:
        return
    evs: list[str] = []
    bad: list[int] = []
    i = 0
    while i < len(keep):
        evs.append("")
        bad.append(0)
        i += 1
    ev_env: Env = inf_env_copy(env)
    loc_hole_ev_stmts(m, ev_env, stmts, keep, evs, bad)
    i = 0
    while i < len(keep):
        et: str = evs[i]
        if bad[i] == 0 and et != "":
            env.set(keep[i], "list[" + et + "]")
        i += 1
