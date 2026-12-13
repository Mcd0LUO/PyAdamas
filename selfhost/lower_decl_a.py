# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl_a.py —— R73 新增段：lower_decl 尾段（类属性读/存降级，保持每段 <=1200 行）。
# 顺序契约：lower_decl.py → lower_decl_a.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R76：返回注解洞的递归填充（stage0 fill_holes_recursive 的窄子集扩展）──
# R56 的 hole_expr_ty 只认 Name/同构 list 字面量/sorted/直接调用；返回注解里的
# **嵌套洞**（dict[str, list]、tuple[int, list]、set）此前完全不填，于是函数按
# list[unknown] 返回，调用点把「真实为 list[float] 的容器」当 unknown 读，浮点
# 元素被当整数机器字打印（tests/run/202 的根因）。这里按「注解树结构 ↔ 返回
# 表达式静态类型文本」逐层对齐填洞：只在注解里确有裸容器洞、且所有 return
# 表达式收敛到同一个不含 unknown 的具体类型时填；任何不确定形态 fail-closed，
# 保持洞原样（标注为 Any 的 unknown 是饱和类型，不是洞，原样保留）。
def hole_ctr_base(nm: str) -> str:
    # 裸容器名 -> 容器基名；非容器（含 Any/int/类名/别名）返回 ""。
    if nm == "list" or nm == "List":
        return "list"
    if nm == "dict" or nm == "Dict":
        return "dict"
    if nm == "set" or nm == "Set":
        return "set"
    if nm == "tuple" or nm == "Tuple":
        return "tuple"
    return ""


def hole_ann_has(n: Node) -> int:
    # 注解树里是否含「裸容器」洞：未写参数的 list/dict/set/tuple（含嵌套参数里
    # 的洞）。Subscript 只查参数——list[int] 的基名不是洞。
    if n.kind == "BIN" and n.head == "Subscript":
        i: int = 1
        while i < len(n.kids):
            if hole_ann_has(n.kids[i]) == 1:
                return 1
            i += 1
        return 0
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        if hole_ctr_base(head_args(n.head)) != "":
            return 1
        return 0
    i = 0
    while i < len(n.kids):
        if hole_ann_has(n.kids[i]) == 1:
            return 1
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if hole_ann_has(gk[ii]) == 1:
                return 1
            ii += 1
        j += 1
    return 0


def hole_ty_split(ty: str) -> list[str]:
    lb: int = ty.find("[")
    if lb <= 0 or ty[len(ty) - 1] != "]":
        return []
    parts: list[str] = ty_split_top(ty[lb + 1:len(ty) - 1])
    parts.insert(0, ty[0:lb])
    return parts


def hole_fill_ann(m: IrMod, env: Env, ann: Node, inf: str) -> str:
    # 用返回表达式的具体类型 inf 填 ann 里的洞；不可证明时返回 ""（fail-closed）。
    if ann.kind == "LEAF" and ann.head[0:5] == "Name(":
        nm: str = head_args(ann.head)
        if nm == "Any":
            return "unknown"
        base: str = hole_ctr_base(nm)
        if base == "":
            return hole_ann_safe(ann)
        sp: list[str] = hole_ty_split(inf)
        if len(sp) < 2 or sp[0] != base or inf.find("unknown") >= 0:
            return ""
        return inf
    if ann.kind == "BIN" and ann.head == "Subscript" and len(ann.kids) == 2:
        b0: Node = ann.kids[0]
        arg: Node = ann.kids[1]
        if b0.kind != "LEAF" or b0.head[0:5] != "Name(":
            return ""
        base: str = hole_ctr_base(head_args(b0.head))
        sp: list[str] = hole_ty_split(inf)
        if base == "" or len(sp) < 2 or sp[0] != base or inf.find("unknown") >= 0:
            return ""
        if base == "dict":
            if len(sp) != 3 or arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
                return ""
            k: str = hole_fill_ann(m, env, arg.kids[0], sp[1])
            v: str = hole_fill_ann(m, env, arg.kids[1], sp[2])
            if k == "" or v == "":
                return ""
            return "dict[" + k + ", " + v + "]"
        if base == "list" or base == "set":
            if len(sp) != 2:
                return ""
            e: str = hole_fill_ann(m, env, arg, sp[1])
            if e == "":
                return ""
            return base + "[" + e + "]"
        if base == "tuple":
            if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != len(sp) - 1:
                return ""
            txt: str = "tuple["
            i: int = 0
            while i < len(arg.kids):
                if i > 0:
                    txt += ", "
                e2: str = hole_fill_ann(m, env, arg.kids[i], sp[i + 1])
                if e2 == "":
                    return ""
                txt += e2
                i += 1
            return txt + "]"
        return ""
    return ""


def hole_expr_ty_deep(m: IrMod, env: Env, e: Node) -> str:
    # 返回表达式的完整静态类型（stage0 fill_holes 的证据面）；未建模形态 -> ""。
    try:
        return expr_type(m, env, e)
    except ValueError:
        return ""


def hole_common_return(m: IrMod, env: Env, body: list[Node], deep: int) -> str:
    rets: list[str] = []
    hole_scan_returns(m, env, body, rets, deep)
    if len(rets) == 0:
        return ""
    for t in rets:
        if t != rets[0]:
            return ""
    return rets[0]


def ret_hole_fill(m: IrMod, fns: list[Node], bare_r: list[int]) -> None:
    # 返回注解洞填充入口（原 lower_decl.infer_validate 内联块切片）：
    # 1) 裸 list 返回洞沿用 R56 窄证据（hole_expr_ty，保持既有 IR 逐字节口径）；
    # 2) 嵌套洞（dict[str, list] 等）与窄证据失败时，用 return 表达式的完整静态
    #    类型逐层对齐；所有 return 必须收敛到同一具体类型，否则不动（fail-closed）。
    i: int = 0
    while i < len(fns):
        st: Node = fns[i]
        fi: int = fn_find(m, head_args(st.head))
        rg: list[Node] = maybe_grp(st, "returns:")
        deep: int = 0
        if len(rg) == 1 and hole_ann_has(rg[0]) == 1:
            deep = 1
        if fi > 0 and (bare_r[fi - 1] == 1 or deep == 1):
            env: Env = Env()
            pn: list[str] = abi_param_names(st)
            pt: list[str] = m.fn_params[fi - 1]
            ai: int = 0
            while ai < len(pn) and ai < len(pt):
                env.set(pn[ai], pt[ai])
                ai += 1
            bstmts: list[Node] = grp(st, "body:")
            hole_infer_locals(m, env, bstmts)
            refine_empty_locals(m, env, bstmts, [])
            if bare_r[fi - 1] == 1:
                t0: str = hole_common_return(m, env, bstmts, 0)
                if ty_is_list_ty(t0) == 1:
                    m.fn_rets[fi - 1] = t0
            if deep == 1 and m.fn_rets[fi - 1].find("unknown") >= 0:
                t1: str = hole_common_return(m, env, bstmts, 1)
                if t1 != "" and t1.find("unknown") < 0:
                    f2: str = hole_fill_ann(m, env, rg[0], t1)
                    if f2 != "":
                        m.fn_rets[fi - 1] = f2
        i += 1


def cls_cattr_dyn_ok(ci: Cls, name: str) -> int:
    # 实例读类属性时 stage0 按运行期类号派发（class_attr_load_dyn）：只要某个
    # 本地派生类重新声明了同名属性，静态读就不等价。窄子集遇到即 fail-closed。
    i: int = 0
    while i < len(CLASSES):
        k: Cls = CLASSES[i]
        if k.cid != ci.cid and cls_cattr_decl(k, name) >= 0:
            q: int = k.base_cid
            while q >= 0:
                if q == ci.cid:
                    return 0
                q = CLASSES[q].base_cid
        i += 1
    return 1


def cls_cattr_load(m: IrMod, f: IrFn, ci: Cls, name: str) -> int:
    if cls_cattr_dyn_ok(ci, name) == 0:
        unsup("class attribute dynamic dispatch " + ci.name + "." + name)
    oi: int = cls_cattr_owner(ci, name)
    if oi < 0:
        unsup("class attribute not declared: " + ci.name + "." + name)
    owner: Cls = CLASSES[oi]
    di: int = cls_cattr_decl(owner, name)
    ty: str = owner.class_attr_tys[di]
    if ty == "":
        # 非字面量类属性值延迟到类体求值点定型：方法体（先于类体求值编译）
        # 引用它时类型还不知道 -> fail-closed。
        unsup("class attribute type not inferred: " + owner.name + "." + name)
    gi: int = cls_cattr_global(m, owner, name)
    return e_load_global(m, f, gi, ty)


def cls_cattr_store(m: IrMod, f: IrFn, ci: Cls, name: str, v: int, vty: str) -> None:
