# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl_a.py ——新增段：lower_decl 尾段（类属性读/存降级，保持每段 <=1200 行）。
# 顺序契约：lower_decl.py → lower_decl_a.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def fill_bare_list_holes(m: IrMod, body: list[Node]) -> None:
    fns: list[Node] = []
    bare_p: list[list[int]] = []
    bare_r: list[int] = []
    anymark: bool = False
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            fns.append(st)
            fi: int = fn_find(m, head_args(st.head))
            while len(bare_p) < fi:
                bare_p.append([])
                bare_r.append(0)
            if fi > 0:
                pos: int = 0
                ai: int = 0
                while ai < len(st.args_info):
                    a: ArgRec = st.args_info[ai]
                    if a.kind == "posonly" or a.kind == "arg":
                        while len(bare_p[fi - 1]) <= pos:
                            bare_p[fi - 1].append(0)
                        if hole_is_bare_list(a.ann):
                            bare_p[fi - 1][pos] = 1
                            anymark = True
                        pos += 1
                    ai += 1
                rg: list[Node] = maybe_grp(st, "returns:")
                if len(rg) > 0 and hole_is_bare_list(rg[0]):
                    bare_r[fi - 1] = 1
                    anymark = True
                # 返回注解里的**嵌套**洞（dict[str, list] / set / tuple[int, list]）
                # 也走本段尾部的 ret_hole_fill（否则 anymark==0 直接早退，洞停在
                # unknown，调用点把浮点元素当整数机器字，见 tests/run/202）。
                if len(rg) > 0 and hole_ann_has(rg[0]):
                    anymark = True
        i += 1
    if not anymark:
        return
    gty: Env = Env()
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                at: str = hole_ann_safe(m.imports, grp(st, "annotation:")[0])
                if at != "":
                    gty.set(head_args(tg[0].head), at)
        elif st.kind == "LABELED" and st.head == "Assign":
            # T-COV B15：模块级简单赋值的窄类型也是裸 list 形参洞的调用点
            # 证据来源（typecheck 全程序遍历，如 cols = [0] * N）。
            tg2: list[Node] = maybe_grp(st, "target:")
            vg2: list[Node] = maybe_grp(st, "value:")
            if (len(tg2) == 1 and len(vg2) == 1 and tg2[0].kind == "LEAF" and
                    tg2[0].head[0:5] == "Name("):
                nm2: str = head_args(tg2[0].head)
                if gty.find(nm2) < 0:
                    vt2: str = inf_ty_safe(m, gty, vg2[0])
                    if vt2 != "":
                        gty.set(nm2, vt2)
        i += 1
    rnd: int = 0
    while rnd < 2:
        cfi: list[int] = []
        cpos: list[int] = []
        cty: list[str] = []
        i = 0
        while i < len(body):
            hole_walk_calls_coll(m, gty, body[i], cfi, cpos, cty)
            i += 1
        # T-COV B15：函数体内的调用点证据（局部实参类型由窄推断给出，
        # 如 295 的 place 只在 count 里被调用）。证据不可定的函数跳过。
        i = 0
        while i < len(fns):
            stf: Node = fns[i]
            fif: int = fn_find(m, head_args(stf.head))
            if fif > 0:
                py_scope_enter(m.imports, abi_param_names(stf), grp(stf, "body:"))
                try:
                    envf: Env = Env()
                    pnf: list[str] = abi_param_names(stf)
                    ptf: list[str] = m.fn_info[fif - 1].params
                    kf: int = 0
                    while kf < len(pnf) and kf < len(ptf):
                        envf.set(pnf[kf], ptf[kf])
                        kf += 1
                    bf: list[Node] = grp(stf, "body:")
                    inf_collect_locals(m, envf, bf)
                    refine_empty_locals(m, envf, bf, [])
                    kf = 0
                    while kf < len(bf):
                        hole_walk_calls_coll(m, envf, bf[kf], cfi, cpos, cty)
                        kf += 1
                except ValueError:
                    pass
                py_scope_leave(m.imports)
            i += 1
        i = 0
        while i < len(cfi):
            fi = cfi[i]
            pos = cpos[i]
            t: str = cty[i]
            if (fi < len(bare_p) and pos < len(bare_p[fi]) and bare_p[fi][pos] == 1 and
                    t != "" and t != "list[unknown]"):
                # 单类型收敛：该洞的**已知**调用点证据必须同类且都是 list[T]；
                # 证据不可定的调用点（函数体局部实参）不参与否决，"" 不 poison
                # （T-COV B15：513 的模块级访问与 run_case 内调用混合形态）。
                agree: bool = True
                if ty_is_list_ty(t) == 0:
                    agree = False
                for j, item in enumerate(cfi):
                    if item == fi and cpos[j] == pos:
                        if cty[j] != "" and cty[j] != "list[unknown]" and cty[j] != t:
                            agree = False
                if agree and m.fn_info[fi].params[pos] == "list[unknown]":
                    m.fn_info[fi].params = hole_list_replace(m.fn_info[fi].params, pos, t)
            i += 1
        ret_hole_fill(m, fns, bare_r)
        rnd += 1


def _check_func_stream(m: IrMod, n: Node) -> None:
    # T-COV covinf：precompute 期的结构检查（默认值/async/装饰器）保留；
    # 形参/返回的类型支持面检查推迟到 infer_validate（缺注解要等推断回填）。
    # 默认参数值在调用点补（bind_args 的 default_of 口径）；
    # 这里不再整函数拒绝，只要求默认值形态可发射（字面量或模块级全局名）。
    if n.head.find(" async") >= 0:
        async_body_ok(m, n)
    if len(n.dec_exprs) > 0 and ft_decorators_ok(m.imports, n) == 0:
        unsup("decorator")
    # 装饰器组在 desugar 期只对可改写形态摘除；仍留在函数上的装饰器
    # （known 装饰器 / 非值表达式形态）不能静默忽略——此前只查 dec_exprs，
    # parser 把装饰器放在 decorator: 组里，混合装饰器会被直接跳过（静默错值）。
    # @contextmanager：恰好一个 contextlib.contextmanager 装饰器（裸名
    # from-import 或模块属性）由 lower 在 def 点口径调用并重绑定，
    # 其余装饰器仍 fail-closed（unknown 装饰器已在 desugar 改写）。
    gi_d: int = 0
    ndec: int = 0
    cm_ok: bool = True
    while gi_d < len(n.groups):
        if n.groups[gi_d].label[0:10] == "decorator:":
            dk: int = 0
            while dk < len(n.groups[gi_d].kids):
                ndec += 1
                if cm_dec_expr(m.imports, n.groups[gi_d].kids[dk]) == 0:
                    cm_ok = False
                dk += 1
        gi_d += 1
    if ndec > 0 and (ndec != 1 or not cm_ok) and ft_decorators_ok(m.imports, n) == 0:
        unsup("decorator")


def _check_func_body(m: IrMod, n: Node) -> None:
    # 兼容旧调用点：结构 + 已注解部分的类型面（缺注解跳过，交给 infer_validate）。
    _check_func_stream(m, n)
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = inf_ann_safe(m.imports, a.ann)
            if t != "" and sup_ty(m.imports, t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = inf_ret_or_empty(m.imports, n)
    if r != "" and sup_ty(m.imports, r) == 0:
        unsup("non-int return type " + r)


def ty_is_cls(scope_ctx: PyImportContext, t: str) -> bool:
    return t in scope_ctx.registry.declared


def cls_node_used(n: Node, cname: str) -> int:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
            return 1
        # cov-class：类泛型下标构造 `C[int](...)`（类型参数擦除后仍构造）。
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head == "Subscript":
            if (len(fk[0].kids) > 0 and fk[0].kids[0].kind == "LEAF" and
                    fk[0].kids[0].head == "Name(" + cname + ")"):
                return 1
    if is_attribute_expr(n):
        # cov-class：类名当属性接收者（`C.x` 读类属性）也算类被使用
        # （need_class_obj 会为它建类对象单例）。
        if len(n.kids) == 1 and n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    if n.kind == "BIN" and n.head == "Raise" and len(n.kids) >= 1:
        # R-COV：裸类名 raise（raise MyError / raise MyError from None）也算
        # 类被使用（否则平异常类会被「never constructed」fail-closed 误杀）。
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    i: int = 0
    while i < len(n.groups):
        if cls_node_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_node_used_list(n.kids, cname)


def cls_node_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_node_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_used_as_base(ns: list[Node], cname: str) -> bool:
    # cover2：作为别的类的基类出现 = 侧「类对象/方法都被降级」的
    # 使用形态（即便本类从没被构造）。只扫模块级 class 行的 bases。
    i: int = 0
    while i < len(ns):
        st: Node = ns[i]
        if st.kind == "CLASSDEF":
            k: int = 0
            while k < len(st.kids):
                b: Node = st.kids[k]
                if b.kind == "LEAF" and b.head == "Name(" + cname + ")":
                    return True
                k += 1
        i += 1
    return False


def cls_ann_ty(imports_ctx: PyImportContext, n: Node, ctx: str) -> str:
    # T-COV covinf：缺注解记 ""（方法形参推断期回填，infer_validate 兜底）。
    if n.kind == "":
        return ""
    t: str = ann_ty(imports_ctx, n)
    # object/Any 注解 → unknown 域字段（field_heap=2，按注册表
    # 保守释放；值面由 lower 的 unknown 路径处理）。
    if t == "unknown":
        return t
    if sup_ty(imports_ctx, t) == 0:
        # b02ann：错误文本保持 "annotation " 前缀（桶归因与 ann_ty 同口径），
        # 但明确区分「注解形状已解码、下游类型面未建模」的 fail-closed 边界。
        unsup("annotation class member type " + t + " (" + ctx + ")")
    return t


# ── G21：隐式字段（__init__/方法体里 self.x = v，类体无标注）──────────
# typecheck 语义（add_implicit_field +
# 定型）：
#   * 写点 = 声明类自己方法里的 self.x = v（任意方法，检查序 = 方法声明序）；
# * 类体无标注的字段类型由写点值类型定； hint 可定型时字段在方法体检查
#     前按名字字典序预建（apply_field_hints），不可定型时按首写序追加；
#   * 外部写（o.x = v）会让该字段整条放弃定型 → 首写序。
# 本实现只建模可证明的形态，其余 fail-closed：写点类型互不相同 / 值类型推不出 /
# 空 list 字面量（类型洞要等使用点回填，未建模）/ None 初值。


def attr_self_name(tg: Node) -> str:
    # 赋值目标 self.<name> → name；其余（局部/全局/下标/其他属性）→ ""。
    if not is_attribute_expr(tg):
        return ""
    if len(tg.kids) != 1:
        return ""
    b: Node = tg.kids[0]
    if b.kind == "LEAF" and b.head == "Name(self)":
        return tg.head[11:len(tg.head) - 1]
    return ""


# ── cov-class：类属性 / 字段默认值 / 类体求值命名空间 ──────────────
# 口径：类体里无标注的赋值是类属性，存
# 隐藏全局 __pa_cattr_<Cls>_<name>（方法体/实例读到的也是这一份）；带标注的
# 赋值是字段，类体求值结果存 __pyadamas$cbv$<Cls>$<field> 供构造点直接读。
# 本轮只建模「声明类自己那份 + 无派生覆盖」的窄子集：派生类覆盖同名类属性
# （运行期按类号派发 class_attr_load_dyn）与继承属性的 COW 写（子类第一次写
# 时建自己那份 + flag）一律 fail-closed。
def cls_lit_ty(n: Node) -> str:
    # 常量字面量的类型文本；非字面量返回 ""（调用方 fail-closed）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return ""
    inner: str = const_inner(n.head)
    if inner == "None":
        return IR_NONE
    if inner in ("True", "False"):
        return IR_BOOL
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return IR_STR
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        return "bytes"
    if node_has_label(n, "float"):
        return IR_FLOAT
    if inner.startswith("big "):
        return "big"
    if len(inner) > 3 and inner.endswith("u64"):
        return "u64"
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return ""
    return IR_INT


def cls_cattr_decl(ci: Cls, name: str) -> int:
    # 本类自己声明的类属性下标；-1 = 本类没声明（可能继承）。
    i: int = 0
    while i < len(ci.class_attrs):
        if ci.class_attrs[i] == name:
            return i
        i += 1
    return -1


def cls_cattr_owner(scope_ctx: PyImportContext, ci: Cls, name: str) -> int:
    # 沿 base 链找声明该属性的类下标；-1 = 整条链都没声明。
    k: int = ci.cid
    while k >= 0:
        if cls_cattr_decl(scope_ctx.registry.items[k], name) >= 0:
            return k
        k = scope_ctx.registry.items[k].base_cid
    return -1


def cls_cattr_ty(scope_ctx: PyImportContext, ci: Cls, name: str) -> str:
    oi: int = cls_cattr_owner(scope_ctx, ci, name)
    if oi < 0:
        return ""
    return scope_ctx.registry.items[oi].class_attr_tys[cls_cattr_decl(scope_ctx.registry.items[oi], name)]


def cls_cattr_global(m: IrMod, owner: Cls, name: str) -> int:
    di: int = cls_cattr_decl(owner, name)
    if di < 0:
        unsup("class attribute not declared: " + owner.name + "." + name)
    gi: int = owner.class_attr_gis[di]
    if gi < 0:
        gi = gadd(m, "__pa_cattr_" + owner.name + "_" + name,
                  owner.class_attr_tys[di])
        owner.class_attr_gis[di] = gi
    return gi
# ──返回注解洞的递归填充（fill_holes_recursive 的窄子集扩展）──
# 的 hole_expr_ty 只认 Name/同构 list 字面量/sorted/直接调用；返回注解里的
# **嵌套洞**（dict[str, list]、tuple[int, list]、set）此前完全不填，于是函数按
# list[unknown] 返回，调用点把「真实为 list[float] 的容器」当 unknown 读，浮点
# 元素被当整数机器字打印（tests/run/202 的根因）。这里按「注解树结构 ↔ 返回
# 表达式静态类型文本」逐层对齐填洞：只在注解里确有裸容器洞、且所有 return
# 表达式收敛到同一个不含 unknown 的具体类型时填；任何不确定形态 fail-closed，
# 保持洞原样（标注为 Any 的 unknown 是饱和类型，不是洞，原样保留）。
def hole_ctr_base(nm: str) -> str:
    # 裸容器名 -> 容器基名；非容器（含 Any/int/类名/别名）返回 ""。
    if nm in ("list", "List"):
        return "list"
    if nm in ("dict", "Dict"):
        return "dict"
    if nm in ("set", "Set"):
        return "set"
    if nm in ("tuple", "Tuple"):
        return "tuple"
    return ""


def hole_ann_has(n: Node) -> bool:
    # 注解树里是否含「裸容器」洞：未写参数的 list/dict/set/tuple（含嵌套参数里
    # 的洞）。Subscript 只查参数——list[int] 的基名不是洞。
    if n.kind == "BIN" and n.head == "Subscript":
        i: int = 1
        while i < len(n.kids):
            if hole_ann_has(n.kids[i]):
                return True
            i += 1
        return False
    if is_name_expr(n):
        return hole_ctr_base(head_args(n.head)) != ""
    i = 0
    while i < len(n.kids):
        if hole_ann_has(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if hole_ann_has(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def hole_ty_split(ty: str) -> list[str]:
    lb: int = ty.find("[")
    if lb <= 0 or ty[len(ty) - 1] != "]":
        return []
    parts: list[str] = ty_split_top(ty[lb + 1:len(ty) - 1])
    parts.insert(0, ty[0:lb])
    return parts


def hole_fill_ann(m: IrMod, env: Env, ann: Node, inf: str) -> str:
    # 用返回表达式的具体类型 inf 填 ann 里的洞；不可证明时返回 ""（fail-closed）。
    if is_name_expr(ann):
        nm: str = head_args(ann.head)
        if nm == "Any":
            return "unknown"
        base: str = hole_ctr_base(nm)
        if base == "":
            return hole_ann_safe(m.imports, ann)
        sp: list[str] = hole_ty_split(inf)
        if len(sp) < 2 or sp[0] != base or inf.find("unknown") >= 0:
            return ""
        return inf
    if ann.kind == "BIN" and ann.head == "Subscript" and len(ann.kids) == 2:
        b0: Node = ann.kids[0]
        arg: Node = ann.kids[1]
        if not is_name_expr(b0):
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
    # 返回表达式的完整静态类型（fill_holes 的证据面）；未建模形态 -> ""。
    try:
        return expr_type(m, env, e)
    except ValueError:
        return ""


def hole_common_return(m: IrMod, env: Env, body: list[Node], deep: int) -> str:
    rets: list[str] = []
    hole_scan_returns(m, env, body, rets, deep)
    if not rets:
        return ""
    for t in rets:
        if t != rets[0]:
            return ""
    return rets[0]


def ret_hole_fill(m: IrMod, fns: list[Node], bare_r: list[int]) -> None:
    # 返回注解洞填充入口（原 lower_decl.infer_validate 内联块切片）：
    # 1) 裸 list 返回洞沿用窄证据（hole_expr_ty，保持既有 IR 逐字节口径）；
    # 2) 嵌套洞（dict[str, list] 等）与窄证据失败时，用 return 表达式的完整静态
    #    类型逐层对齐；所有 return 必须收敛到同一具体类型，否则不动（fail-closed）。
    i: int = 0
    while i < len(fns):
        st: Node = fns[i]
        fi: int = fn_find(m, head_args(st.head))
        rg: list[Node] = maybe_grp(st, "returns:")
        deep: bool = False
        if len(rg) == 1 and hole_ann_has(rg[0]):
            deep = True
        if fi > 0 and (bare_r[fi - 1] == 1 or deep):
            env: Env = Env()
            pn: list[str] = abi_param_names(st)
            pt: list[str] = m.fn_info[fi - 1].params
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
                    m.fn_info[fi - 1].abi_return = t0
            if deep and m.fn_info[fi - 1].abi_return.find("unknown") >= 0:
                t1: str = hole_common_return(m, env, bstmts, 1)
                if t1 != "" and t1.find("unknown") < 0:
                    f2: str = hole_fill_ann(m, env, rg[0], t1)
                    if f2 != "":
                        m.fn_info[fi - 1].abi_return = f2
        i += 1


def cls_cattr_dyn_ok(scope_ctx: PyImportContext, ci: Cls, name: str) -> bool:
    # Only classes with a declared slot participate in attribute dispatch.
    return cls_cattr_owner(scope_ctx, ci, name) >= 0


def cls_cattr_overrides(scope_ctx: PyImportContext, ci: Cls, name: str) -> list[int]:
    # 运行期类号派发的候选类：所有「MRO 含 ci 且能解析到该属性」的本地类
    # （class_attr_load_dyn 的 overrides，按类名字典序）。
    out: list[int] = []
    i: int = 0
    while i < len(scope_ctx.registry.items):
        k: Cls = scope_ctx.registry.items[i]
        if k.cid != ci.cid and cls_cattr_dyn_ok(scope_ctx, k, name):
            if mi_mro_has(k.mro, ci.cid) == 1:
                out.append(i)
        i += 1
    # 插入排序（类名）：对 unordered_map 结果显式排序，保证 IR 稳定。
    a: int = 1
    while a < len(out):
        b: int = a
        while b > 0 and scope_ctx.registry.items[out[b]].name < scope_ctx.registry.items[out[b - 1]].name:
            t: int = out[b]
            out[b] = out[b - 1]
            out[b - 1] = t
            b -= 1
        a += 1
    return out


def cls_cattr_storage(m: IrMod, ci: Cls, name: str) -> list[int]:
    # 类属性存储解析：[槽, 标志, 父槽]。
    # 声明类自己那份无标志；COW 写过的子类用自己的槽 + 标志（读时按标志
    # 二选一）；其余沿 base 链向上找最近的 COW 祖先。
    oi: int = cls_cattr_owner(m.imports, ci, name)
    if oi < 0:
        return [-1, -1, -1]
    if ci.cid == oi:
        return [cls_cattr_global(m, m.imports.registry.items[oi], name), -1, -1]
    if cls_cattr_decl(ci, name) >= 0:
        return [cls_cattr_global(m, ci, name), -1, -1]
    if ci.cowed.get(name, 0) == 1:
        ty: str = cls_cattr_ty(m.imports, ci, name)
        own_gi: int = gadd(m, "__pa_cattr_" + ci.name + "_" + name, ty)
        flag_gi: int = gadd(m, "__pa_cattr_own_" + ci.name + "_" + name, IR_INT)
        parent_gi: int = cls_cattr_global(m, m.imports.registry.items[oi], name)
        return [own_gi, flag_gi, parent_gi]
    q: int = ci.base_cid
    while q >= 0 and q != oi:
        if m.imports.registry.items[q].cowed.get(name, 0) == 1:
            return cls_cattr_storage(m, m.imports.registry.items[q], name)
        q = m.imports.registry.items[q].base_cid
    return [cls_cattr_global(m, m.imports.registry.items[oi], name), -1, -1]


def cls_cattr_load(m: IrMod, f: IrFn, ci: Cls, name: str) -> int:
    # 类属性读（静态接收者）：有 COW 标志的类先按标志选自己那份或父份
    # 。
    st: list[int] = cls_cattr_storage(m, ci, name)
    if st[0] < 0:
        unsup("class attribute not declared: " + ci.name + "." + name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    if ty == "":
        # 非字面量类属性值延迟到类体求值点定型：方法体（先于类体求值编译）
        # 引用它时类型还不知道 -> fail-closed。
        unsup("class attribute type not inferred: " + ci.name + "." + name)
    if st[1] < 0:
        return e_load_global(m, f, st[0], ty)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    own: int = fn_new_block(f, "cattr.own")
    parent: int = fn_new_block(f, "cattr.parent")
    end: int = fn_new_block(f, "cattr.end")
    fv: int = e_load_global(m, f, st[1], IR_INT)
    e_branch(m, f, fv, own, parent)
    fn_switch(f, own)
    e_store_slot(m, f, tmp, e_load_global(m, f, st[0], ty))
    e_jump(m, f, end)
    fn_switch(f, parent)
    e_store_slot(m, f, tmp, e_load_global(m, f, st[2], ty))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cls_cattr_load_dyn(m: IrMod, f: IrFn, ci: Cls, name: str, obj: int) -> int:
    # 实例读类属性：静态类型可能只是基类，值却是子类 -> 按运行期类号派发
    # （class_attr_load_dyn；没有派生类覆盖时退化成静态读）。
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        return cls_cattr_load(m, f, ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    end: int = fn_new_block(f, "cattr.dyn.end")
    cid: int = e_call_rt(m, f, "pa_obj_class_id", IR_INT, [obj])
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.dyn.hit")
        nxt: int = fn_new_block(f, "cattr.dyn.next")
        eq: int = e_cmp(m, f, "eq", cid, e_const_int(m, f, k.cid))
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        e_store_slot(m, f, tmp, cls_cattr_load(m, f, k, name))
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_store_slot(m, f, tmp, cls_cattr_load(m, f, ci, name))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cls_cattr_load_dyn_cls(m: IrMod, f: IrFn, ci: Cls, name: str, clsv: int) -> int:
    # 类对象值（@classmethod 的 cls）读类属性：cls 是运行期类对象，按指针
    # 同一性选择实际类那份（等价于子类特化副本；继承调用把接收
    # 者类对象传进来）。
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        return cls_cattr_load(m, f, ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    end: int = fn_new_block(f, "cattr.cls.end")
    a0: int = e_mov(m, f, clsv, IR_INT)
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.cls.hit")
        nxt: int = fn_new_block(f, "cattr.cls.next")
        a1: int = e_mov(m, f, class_obj_ref(m, f, k.name), IR_INT)
        eq: int = e_cmp(m, f, "eq", a0, a1)
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        e_store_slot(m, f, tmp, cls_cattr_load(m, f, k, name))
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_store_slot(m, f, tmp, cls_cattr_load(m, f, ci, name))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cattr_mark_target(scope_ctx: PyImportContext, n: Node) -> None:
    # 类属性写目标（`Cls.attr = v` / `Cls.attr += v`，含元组解包目标）：把
    # 非声明类标记成 COW 写点。
    if is_attribute_expr(n):
        attr: str = n.head[11:len(n.head) - 1]
        b: Node = n.kids[0]
        if is_name_expr(b):
            ci: int = cls_find(scope_ctx, head_args(b.head))
            if ci >= 0 and cls_cattr_decl(scope_ctx.registry.items[ci], attr) < 0:
                if cls_cattr_owner(scope_ctx, scope_ctx.registry.items[ci], attr) >= 0:
                    scope_ctx.registry.items[ci].cowed[attr] = 1
    elif n.kind == "SEQ" or (n.kind == "BIN" and n.head == "Tuple"):
        i: int = 0
        while i < len(n.kids):
            cattr_mark_target(scope_ctx, n.kids[i])
            i += 1


def cattr_mark_walk(scope_ctx: PyImportContext, n: Node) -> None:
    if n.kind == "LABELED":
        if n.head == "Assign" or n.head[0:10] == "AugAssign(":
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    cattr_mark_target(scope_ctx, n.groups[j].kids[0])
                j += 1
    i: int = 0
    while i < len(n.kids):
        cattr_mark_walk(scope_ctx, n.kids[i])
        i += 1
    j = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            cattr_mark_walk(scope_ctx, gk[ii])
            ii += 1
        j += 1


def cattr_mark_module(scope_ctx: PyImportContext, body: list[Node]) -> None:
    # 类属性 COW 预扫描：类外写点（含函数体内）在方法体降级之前定稿。
    i: int = 0
    while i < len(body):
        cattr_mark_walk(scope_ctx, body[i])
        i += 1


def cls_cattr_store_dyn_cls(m: IrMod, f: IrFn, ci: Cls, name: str, v: int,
                            vty: str, clsv: int) -> None:
    # 类对象值（cls）写类属性：按类对象同一性选择实际类那份（继承调用时
    # cls 可能是子类；等价于子类特化副本 + COW 存储）。
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        cls_cattr_store(m, f, ci, name, v, vty)
        return
    end: int = fn_new_block(f, "cattr.clsstore.end")
    a0: int = e_mov(m, f, clsv, IR_INT)
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.clsstore.hit")
        nxt: int = fn_new_block(f, "cattr.clsstore.next")
        a1: int = e_mov(m, f, class_obj_ref(m, f, k.name), IR_INT)
        eq: int = e_cmp(m, f, "eq", a0, a1)
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        cls_cattr_store(m, f, k, name, v, vty)
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    cls_cattr_store(m, f, ci, name, v, vty)
    e_jump(m, f, end)
    fn_switch(f, end)


def cls_cattr_store(m: IrMod, f: IrFn, ci: Cls, name: str, v: int, vty: str) -> None:
    # 继承属性的 COW 写（子类/任意类第一次在类外写时建自己那份 +
    # __pa_cattr_own_<Cls>_<name> 标志；口径 = class_attr_store）。
    di: int = cls_cattr_decl(ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    if di >= 0 and ci.class_attr_tys[di] == "":
        # 首次（类体）求值：值静态类型即类属性类型。
        ci.class_attr_tys[di] = vty
        ty = vty
    if ty == "":
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    v = coerce(m, f, v, vty, ty)
    st: list[int] = cls_cattr_storage(m, ci, name)
    if st[0] < 0:
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    store_global(m, f, st[0], v)
    if st[1] >= 0:
        store_global(m, f, st[1], e_const_int(m, f, 1))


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
def imp_ty_ok(scope_ctx: PyImportContext, ty: str) -> int:
    # hint_type_supported 的本子集镜像：标量/容器/local class 可跨轮定型。
    if ty == IR_INT or ty == IR_BOOL or ty == IR_STR or ty == IR_FLOAT:
        return 1
    if ty in ("bytes", "u64", "big", "complex"):
        return 1
    if ty_is_cls(scope_ctx, ty):
        return 1
    if ty_is_list_ty(ty) == 1:
        return imp_ty_ok(scope_ctx, scope_ctx.semantic.types.list_element(ty))
    if ty_is_dict_ty(ty):
        ps: list[str] = ty_split_top(ty[5:len(ty) - 1])
        if len(ps) == 2:
            if imp_ty_ok(scope_ctx, ps[0]) == 1 and imp_ty_ok(scope_ctx, ps[1]) == 1:
                return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        es: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
        i: int = 0
        while i < len(es):
            if imp_ty_ok(scope_ctx, es[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def imp_rhs_ty(scope_ctx: PyImportContext, n: Node, pn: list[str], pt: list[str], ns: list[str],
               ts: list[str], ci: Cls, cn: list[str], cty: list[str],
               ctx: str) -> str:
    # 隐式字段初值的静态类型（最小推断：常量/形参/局部名/一元表达式/已见 self
    # 字段/类构造/列表字面量）。
    k: str = n.kind
    ext: str = imp_rhs_ext_ty(scope_ctx, n, pn, pt, ns, ts, ci, cn, cty, ctx)
    if ext != "":
        return ext
    if k == "LEAF":
        h: str = n.head
        if h.startswith("Name("):
            nm: str = head_args(h)
            if nm in ("True", "False"):
                return IR_BOOL
            i: int = 0
            while i < len(pn):
                if pn[i] == nm:
                    if pt[i] == IR_NONE:
                        return "unknown"
                    if pt[i] == "":
                        # 未注解形参在预扫描期没有类型证据（推断在
                        # prescan 之后）。对「字段初值 = 未注解形参」
                        # 的定型同样只能落到 unknown（值面由注册表 retain/
                        # 释放）；按 unknown 布局，不把整个类拒编。
                        return "unknown"
                    return pt[i]
                i += 1
            i = imp_env_find(ns, nm)
            if i >= 0:
                if ts[i] == "" or ts[i] == IR_NONE:
                    unsup("implicit field " + ctx + " initializer local " + nm)
                return "" if ts[i] == "list[]" else ts[i]
            unsup("implicit field " + ctx + " initializer name " + nm +
                  " (非形参/局部推断未建模)")
        if h.startswith("Constant("):
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return "unknown"
            if node_has_label(n, "float"):
                return IR_FLOAT
            if inner:
                c0: str = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1: str = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner.startswith("big "):
                return "big"
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                return IR_FLOAT
            return IR_INT
        unsup("implicit field " + ctx + " initializer leaf " + h)
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            # G21：空 list 初值 = 元素类型洞，返回 "" 记成待回填；
            # 使用点（append 实参）证据唯一时回填 list[T]，否则 fail-closed。
            return ""
        et: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        i2: int = 1
        while i2 < len(n.kids):
            if imp_rhs_ty(scope_ctx, n.kids[i2], pn, pt, ns, ts, ci, cn, cty, ctx) != et:
                unsup("implicit field " + ctx + " list elements differ in type")
            i2 += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            if is_name_expr(fk[0]):
                cnm: str = head_args(fk[0].head)
                if ty_is_cls(scope_ctx, cnm):
                    return cnm
                # 模块链：返回 unknown 的内建原语当隐式字段初值（weakref.py
                # 的 self._t = _weakref_new(obj) → 字段类型 unknown）。
                if intrin_ret_ty(cnm) == "unknown":
                    return "unknown"
        unsup("implicit field " + ctx + " initializer call (非类构造未建模)")
    if k == "BIN" and n.head[0:11] == "Attribute(.":
        at: str = attr_self_name(n)
        if at != "":
            fi: int = cls_field_find(ci, at)
            if fi >= 0:
                return ci.field_tys[fi]
            for i3, item in enumerate(cn):
                if item == at:
                    return cty[i3]
            # cov-class：类属性遮蔽出的隐式字段，初值类型 = 类属性类型。
            if cls_cattr_owner(scope_ctx, ci, at) >= 0:
                return cls_cattr_ty(scope_ctx, ci, at)
        # Field layout is finalized after the scan. Earlier classes may
        # already have stable implicit field evidence but no offset yet.
        if at == "" and is_name_expr(n.kids[0]):
            obj_ty: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
            owner: int = cls_find(scope_ctx, obj_ty)
            if owner >= 0:
                field: str = n.head[11:len(n.head) - 1]
                pos: int = cls_field_find(scope_ctx.registry.items[owner], field)
                if pos >= 0:
                    return scope_ctx.registry.items[owner].field_tys[pos]
                pos = idx_in_list(field, scope_ctx.registry.items[owner].imp_names)
                if pos >= 0 and scope_ctx.registry.items[owner].imp_tys[pos] != "":
                    return scope_ctx.registry.items[owner].imp_tys[pos]
        unsup("implicit field " + ctx + " initializer attribute (非已知 self 字段)")
    if k == "BIN" and n.head[0:8] == "UnaryOp(":
        # G21：一元表达式（UMap.before = -1 等）；按操作数静态类型定型
        # （UnaryOp 规则：not→bool；~ 定宽保宽、
        # bool→int；+/- 上 bool→int、float/u64/big 保持）。
        uop: str = head_args(n.head)
        ut: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if uop == "not":
            return IR_BOOL
        if uop in ("-", "+"):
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
        lt: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        rt: str = imp_rhs_ty(scope_ctx, n.kids[1], pn, pt, ns, ts, ci, cn, cty, ctx)
        result: str = imp_binary_ty(scope_ctx, op, lt, rt)
        if result != "":
            return result
        # object/unknown 域的二元运算结果是 unknown（typecheck：
        # 操作数类型未知时不收窄，运行期按标签分派）。字段写点按 unknown
        # 记账（imp_add_write 的 unknown 吸收），不猜具体类型。
        if lt == "unknown" or rt == "unknown":
            return "unknown"
        unsup("implicit field " + ctx + " initializer binop " + op)
    unsup("implicit field " + ctx + " initializer kind " + k + " " + n.head)
    return ""
