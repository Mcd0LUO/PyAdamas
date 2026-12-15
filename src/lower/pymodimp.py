# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymodimp.py —— R66 B03：纯 Python 模块 from-import 收尾段（函数内绑定局部槽、
#   *args 变长模块函数支持：接口签名/调用点打包；从 lower_pymod.py 尾段切出保每段 <=1200 行）。
# 顺序契约：lower_pymod.py → lower_pymodimp.py → lower_pymodcls.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def ft_cb_float_ok(ft: str) -> int:
    # 回调可按 double 调用：两个形参都是 float/unknown 域。
    ps: list[str] = ft_cb_params(ft)
    if len(ps) < 2:
        return 0
    i: int = 0
    while i < 2:
        if ps[i] != IR_FLOAT and ps[i] != "unknown":
            return 0
        i += 1
    return 1


def ft_elem_fp_like(elem: str) -> int:
    if elem == "" or elem == "unknown" or elem == IR_FLOAT or elem == IR_INT or elem == IR_BOOL:
        return 1
    return 0


def ft_join(a: str, b: str) -> str:
    # stage0 typecheck join 在 reduce 初始化值上的可见子集：同域 / 整型与
    # 浮点的公共上界 = float；unknown 与任意 = unknown。
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    if a == IR_NONE:
        return b + " | None"
    if b == IR_NONE:
        return a + " | None"
    fa: int = 0
    if a == IR_FLOAT:
        fa = 1
    fb: int = 0
    if b == IR_FLOAT:
        fb = 1
    if fa != fb:
        other: str = a
        if fa == 1:
            other = b
        if other == IR_INT or other == IR_BOOL:
            return IR_FLOAT
    return "unknown"


def ft_reduce_ret(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 2 or len(args) > 3:
        return "unknown"
    ft: str = expr_type(m, env, args[0])
    elem: str = iter_elem_ty_of(expr_type(m, env, args[1]))
    base: str = elem
    if ft_cb_fp(ft) == 1 and ft_elem_fp_like(elem) == 1:
        base = IR_FLOAT
    if len(args) == 3:
        return ft_join(base, expr_type(m, env, args[2]))
    return base


def ft_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # functools.<原生成员>(...) 的静态结果类型；装饰器专用成员返回 unknown。
    if member == "reduce":
        return ft_reduce_ret(m, env, n)
    if member == "partial":
        return ft_partial_ret(m, env, n)
    return "unknown"


def ft_imp_call_ret(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    mem: str = ft_imp_member(cnm)
    if mem == "":
        return ""
    return ft_call_ret(m, env, n, mem)


def ft_reduce_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if call_has_keywords(n) == 1:
        unsup("functools.reduce() does not take keyword arguments")
    if len(args) < 2 or len(args) > 3:
        unsup("functools.reduce() expects 2 or 3 arguments")
    ft: str = expr_type(m, env, args[0])
    if ft != "unknown" and ft[0:5] != "func(":
        unsup("functools.reduce() expects a function")
    rt: str = ft_reduce_ret(m, env, n)
    xt: str = expr_type(m, env, args[1])
    elem0: str = iter_elem_ty_of(xt)
    cb_fp: int = ft_cb_fp(ft)
    if cb_fp == 0:
        ps: list[str] = ft_cb_params(ft)
        if len(ps) >= 2:
            f0: int = 0
            if ps[0] == IR_FLOAT:
                f0 = 1
            f1: int = 0
            if ps[1] == IR_FLOAT:
                f1 = 1
            if f0 != f1:
                unsup("reduce() callback must take two float parameters or none")
    if cb_fp == 1 and ft_elem_fp_like(elem0) == 0:
        unsup("reduce() over non-numeric elements cannot use a float callback")
    # 求值序与 stage0 一致：f、iterable、initial。
    fv: int = gen_expr(m, f, env, args[0])
    outp: list[str] = [""]
    xs: int = seq_as_list_lower(m, f, env, args[1], outp)
    elem: str = outp[0]
    use_fp: int = 0
    if rt == IR_FLOAT or cb_fp == 1:
        use_fp = 1
    if use_fp == 1 and elem != IR_FLOAT and elem != "unknown":
        if ft_cb_float_ok(ft) == 0:
            unsup("reduce() over mixed int/float requires a float callback")
        conv: int = promote_container(m, f, xs, "list[" + elem + "]", "list[float]")
        if conv < 0:
            unsup("reduce() over this element type is not supported yet")
        xs = conv
    has_init: int = 0
    if len(args) == 3:
        has_init = 1
    if use_fp == 1:
        init: int = e_const_float(m, f, 0.0)
    else:
        init = e_const_int(m, f, 0)
    if has_init == 1:
        ity: str = expr_type(m, env, args[2])
        iv: int = gen_expr(m, f, env, args[2])
        init = coerce(m, f, iv, ity, rt)
    hflag: int = e_const_int(m, f, has_init)
    sym: str = "pa_functools_reduce"
    if use_fp == 1:
        sym = "pa_functools_reduce_f"
    v: int = e_call_rt(m, f, sym, rt, [fv, xs, init, hflag])
    if is_heap(rt) == True:
        rc_temp_push_borrowed(m, f, v)
    return v


def ft_gen(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if member == "reduce":
        return ft_reduce_gen(m, f, env, n)
    if member == "wraps":
        unsup("functools.wraps() is only supported as a decorator")
    if member == "partial":
        return ft_partial_gen(m, f, env, n)
    if member == "lru_cache":
        unsup("functools.lru_cache() is only supported as a decorator")
    unsup("functools." + member + " is not supported")
    return -1


def ft_imp_gen(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    return ft_gen(m, f, env, n, ft_imp_member(cnm))
def pymod_va_empty(m: IrMod, f: IrFn, vty: str) -> int:
    # *args 打包表（无实参也要传空表）：stage0 vararg_list 的懒建形态。
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(lty)
    if vk == 3:
        vk = 2
    z: int = e_const_int(m, f, 0)
    k: int = e_const_int(m, f, vk)
    l: int = e_call_rt(m, f, "pa_list_new", lty, [z, k])
    rc_temp_push(m, f, l)
    return l


def pymod_va_arg(m: IrMod, f: IrFn, vlist: int, v: int, aty: str, vty: str) -> int:
    # stage0 Lowerer::bind_args 的 *args 打包（src/lower/call.cpp append_vararg）：
    # 实参求值后 coerce 到元素类型 → 按元素种类 retain → 首次写入时懒建表 → append。
    v = coerce(m, f, v, aty, vty)
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(lty)
    if vk == 3:
        vk = 2
    if vk != 0:
        # stage0 retain_elem(v, kind)：静态堆值恒 rc_inc（**不走** fresh take ——
        # 与 move_fresh 不同，临时栈引用仍由语句水位兜底）。
        if is_heap(aty) == 1:
            rc_inc(m, f, v)
        else:
            rc_inc_unknown(m, f, v)
    if vlist < 0:
        vlist = pymod_va_empty(m, f, vty)
    hk: int = e_const_int(m, f, heap_arg_of(vty))
    e_call_rt_void(m, f, "pa_list_append", [vlist, v, hk])
    return vlist


def pymod_from_slot_bind(m: IrMod, f: IrFn, nm: str, ty: str, mod: str, mem: str) -> None:
    # 函数内 from-import：stage0 实测绑定是**局部槽**（非全局）：
    #   import.module → load extern 全局 → rc_inc → load 旧槽 → store 槽 → rc_dec 旧值。
    sl: int = fn_slot_new(f, ty)
    f.slot_names[sl] = nm
    ge: int = pymod_extern_global(m, mod, mem, ty)
    v: int = e_load_global(m, f, ge, ty)
    rc_inc(m, f, v)
    old: int = e_load_slot(m, f, sl, ty)
    e_store_slot(m, f, sl, v)
    rc_dec(m, f, old)


def pymod_fromimport(m: IrMod, f: IrFn, n: Node, env: Env) -> int:
    # from <纯 Python 模块> import a, b：import.module + 绑定初始化 IR。
    # 返回 0 = 不是纯 Python 模块（交回 R45 native 路径）。
    mod0: str = n.head[11:len(n.head) - 1]
    if pymod_is_module(mod0) == 0:
        return 0
    if pymod_ensure(m.srcpath, mod0) == 0:
        unsup("from-import " + mod0 + " (模块源未找到/接口提取失败)")
    labs: list[str] = n.labels
    j: int = 0
    while j < len(labs):
        if labs[j] == "*":
            unsup("from-import " + mod0 + " *")
        j += 1
    pymod_emit_import(m, f, mod0)
    j = 0
    while j < len(labs):
        nm: str = labs[j]
        r: int = pymod_from_row(nm)
        if r < 0:
            # R66 B03：函数内 from-import 不走模块级预扫描（只递归 IF/WHILE/FOR），
            # 按已加载的模块接口表就地登记绑定（stage0 typecheck 在函数作用域
            # 直接 declare same）。
            pymod_from_register(mod0, nm)
            r = pymod_from_row(nm)
        if r < 0:
            unsup("from-import " + mod0 + " member " + nm + " (模块成员表未建模)")
        kind: int = PY_FROM_KIND[r]
        mem: str = PY_FROM_MEM[r]
        ty: str = PY_FROM_TY[r]
        if mod_is_toplevel_label(m, f.label) == 0:
            # R88：模块**类**的 from-import 绑定是**编译期别名**（无 IR）：
            # stage0 把 mod->classes 的成员登记进 imported_classes_[bind]，
            # 调用点按「构造」降级（construct_imported），不是实例 __call__。
            # 函数内的 from-import 也一样（stage0 的 imported_classes_ 不分
            # 作用域）——此前一律建局部槽，导致 Decimal(...) 被当成实例调用
            # 而报「module class Decimal has no __call__」。
            if kind == 3 or kind == 4:
                env.set(nm, ty)
                j += 1
                continue
            # R66 B03：函数内 from-import 绑定是局部槽（stage0 实测有初始化 IR；
            # 此前按「编译期别名、无 IR」跳过，导致绑定名调用找不到槽）。
            pymod_from_slot_bind(m, f, nm, ty, mod0, mem)
            env.set(nm, ty)
            j += 1
            continue
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("from-import " + mod0 + " member " + nm + " (绑定全局缺失)")
        if kind == 1:
            ge: int = pymod_extern_global(m, mod0, mem, ty)
            v: int = e_load_global(m, f, ge, ty)
            rc_inc(m, f, v)
            old: int = e_load_global(m, f, gi, ty)
            e_store_global_raw(m, f, gi, v)
            rc_dec(m, f, old)
        elif kind == 2:
            ge2: int = pymod_extern_global(m, mod0, mem, ty)
            v2: int = e_load_global(m, f, ge2, ty)
            e_store_global_raw(m, f, gi, v2)
        j += 1
    return 1
# ── R48 纯 Python stdlib 源模块的**类**（B04 模块类，XL）──────────────────
# 背景：R46 pymod 管线把纯 Python stdlib 模块的顶层函数/常量接入后，B04 剩余大头
# 是模块**类**（queue.Queue/io.StringIO/weakref.ref/threading.Lock/configparser/
# argparse/itertools/...）。stage0 对模块类的口径（src/ir/module_symbols.cpp +
# src/lower/module/import.cpp 的 construct_imported + src/typecheck 的类布局）：
#   * 模块类构造 = extern 全局 `pyadamas$<mod>$v$0$n$<Cls>`（类型 = __init__ 的
#     调用签名 `func(pos=?, *, kw=?) -> None`）+ load.global + 间接 call（结果静态
#     类型 = 类名）+ def_heap（rc_temp/take）；
#   * 方法调用 = vcall recv[slot](recv, ...)；slot = 模块内按方法名首现序分配
#     （方法槽按名字在**模块内**全局唯一；property 用 @get:/@set:/@del: 前缀）；
#   * 静态类型 = 类名；方法/属性签名由模块源码 AST 机械提取（与 R46 顶层函数同
#     口径：注解 + 字面量默认值），未注解的返回类型 stage0 由函数体推断 —— 本段
#     不建模推断，调用即 fail-closed（不猜类型，绝不静默错值）；
#   * 属性读 = field.get recv+8*(1+idx)（注解字段；基类字段在前）；
#   * 扁平异常类（pass-only）：raise/except 走异常**名字**字符串（pa_exc_matches /
#     pa_eh_raise），不构造实例。
# 所有形态不匹配一律 fail-closed 并归因「模块类未建模」，不做逐模块特判。

# 状态表（仅本段使用；pymod_reset 每次 lower_module_ir 开头清空）──────
# 类表：每类一段
PM_C_KEY: list[str] = []      # mod.Cls（唯一键）
PM_C_MOD: list[str] = []
PM_C_NAME: list[str] = []
PM_C_BASE: list[str] = []     # 同模块基类名（"" = 无）
PM_C_BAD: list[int] = []      # 1 = 类形态未建模（未知/多基类、类体其它语句...）
PM_C_EXC: list[int] = []      # 1 = 基类链到内建异常
PM_C_RICH: list[int] = []     # 1 = 富异常（有字段/方法），非扁平异常
PM_C_DYN: list[int] = []      # 1 = 动态属性类（needs_dict：非字面量 setattr/getattr）
PM_C_NODE: list[Node] = []    # 类定义 AST（动态属性判定用）
PM_C_FBASE: list[int] = []    # 基类字段数（布局偏移用）
PM_C_FNAMES: list[list[str]] = []
PM_C_FTYS: list[list[str]] = []
PM_C_MS: list[int] = []       # 方法表起始下标
PM_C_MN: list[int] = []       # 方法数
# R49：__init__ 内 `self.x = <字面量>` 的隐式字段类型（仅用于方法返回类型
# 推断；类布局/field 偏移仍只按注解字段，避免影响既有 accepted 用例的偏移）。
PM_C_IMFN: list[list[str]] = []
PM_C_IMTY: list[list[str]] = []
# 方法表（扁平；每类连续一段）
PM_M_NAME: list[str] = []
PM_M_KIND: list[int] = []     # 0 normal 1 static 2 classmethod 3 @get 4 @set 5 @del 9 unsupported
PM_M_SLOT: list[int] = []
PM_M_PTYS: list[list[str]] = []
PM_M_PNAMES: list[list[str]] = []
PM_M_DEFS: list[list[str]] = []
PM_M_RET: list[str] = []      # "" = 未注解/未建模
PM_M_RET_ANN: list[str] = []  # 原始返回注解（"" = 未注解；hoist 推断口径用）
# 每模块方法槽空间（stage0 的 method_slots_ 是**每编译单元**一张表）
PM_SLOT_MOD: list[str] = []
PM_SLOT_KEY: list[str] = []
PM_SLOT_VAL: list[int] = []
# 类型名 -> 类下标（模块类在 IR 里的静态类型文本 = 类名）
PM_TY_NAME: list[str] = []
PM_TY_CI: list[int] = []


def pymodcls_reset() -> None:
    while len(PM_C_KEY) > 0:
        PM_C_KEY.pop()
        PM_C_MOD.pop()
        PM_C_NAME.pop()
        PM_C_BASE.pop()
        PM_C_BAD.pop()
        PM_C_EXC.pop()
        PM_C_RICH.pop()
        PM_C_DYN.pop()
        PM_C_NODE.pop()
        PM_C_FBASE.pop()
        PM_C_FNAMES.pop()
        PM_C_FTYS.pop()
        PM_C_MS.pop()
        PM_C_MN.pop()
        PM_C_IMFN.pop()
        PM_C_IMTY.pop()
    while len(PM_M_NAME) > 0:
        PM_M_NAME.pop()
        PM_M_KIND.pop()
        PM_M_SLOT.pop()
        PM_M_PTYS.pop()
        PM_M_PNAMES.pop()
        PM_M_DEFS.pop()
        PM_M_RET.pop()
        PM_M_RET_ANN.pop()
    while len(PM_SLOT_MOD) > 0:
        PM_SLOT_MOD.pop()
        PM_SLOT_KEY.pop()
        PM_SLOT_VAL.pop()
    while len(PM_TY_NAME) > 0:
        PM_TY_NAME.pop()
        PM_TY_CI.pop()


# ── 符号名（ir/module_symbols.cpp 的 mangle_component + $n$ 约定）────
def pymodcls_mangle(s: str) -> str:
    if s == "":
        return "_0"
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        o: int = ord(c)
        alnum: int = 0
        if o >= 48 and o <= 57:
            alnum = 1
        if o >= 65 and o <= 90:
            alnum = 1
        if o >= 97 and o <= 122:
            alnum = 1
        if alnum == 1:
            out += c
        elif c == "_":
            out += "_1"
        elif c == ".":
            out += "_2"
        elif c == "-":
            out += "_3"
        elif c == "@":
            out += "_5"
        else:
            out += "_4"
            out += "0123456789abcdef"[o >> 4]
            out += "0123456789abcdef"[o & 15]
        i += 1
    return out


def pymodcls_symbol(mod: str, cls: str) -> str:
    # module_class_new_symbol：pyadamas$<enc(mod)>$v$0$n$<Cls>（version 默认 0）。
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$n$" + cls


def pymodcls_key(mod: str, cls: str) -> str:
    return mod + "." + cls


def pymodcls_find(key: str) -> int:
    i: int = 0
    while i < len(PM_C_KEY):
        if PM_C_KEY[i] == key:
            return i
        i += 1
    return -1


def pymodcls_of_attr(mod: str, member: str) -> int:
    return pymodcls_find(pymodcls_key(mod, member))


# ── 方法槽（模块内按 key 首现序；与 src/typecheck 的 intern_method_slot 同步）
def pymodcls_slot(mod: str, key: str) -> int:
    i: int = 0
    n: int = 0
    while i < len(PM_SLOT_MOD):
        if PM_SLOT_MOD[i] == mod:
            if PM_SLOT_KEY[i] == key:
                return PM_SLOT_VAL[i]
            n += 1
        i += 1
    PM_SLOT_MOD.append(mod)
    PM_SLOT_KEY.append(key)
    PM_SLOT_VAL.append(n)
    return n


def pymodcls_kind_of_dec(decs: list[Node]) -> int:
    # 方法装饰器：只认 property/staticmethod/classmethod 与 x.setter/x.deleter/x.getter。
    kind: int = 0
    i: int = 0
    while i < len(decs):
        d: Node = decs[i]
        dn: str = ""
        if d.kind == "LEAF" and d.head[0:5] == "Name(":
            dn = head_args(d.head)
            if dn == "property":
                kind = 3
            elif dn == "staticmethod":
                kind = 1
            elif dn == "classmethod":
                kind = 2
            else:
                return 9
        elif d.kind == "BIN" and d.head[0:11] == "Attribute(.":
            dn = d.head[11:len(d.head) - 1]
            if dn == "setter":
                kind = 4
            elif dn == "deleter":
                kind = 5
            elif dn == "getter":
                kind = 3
            else:
                return 9
        else:
            return 9
        i += 1
    return kind


def pymodcls_scan_method(ci: int, fn: Node) -> None:
    mod: str = PM_C_MOD[ci]
    mn: str = head_args(fn.head)
    # 方法装饰器保存在 FUNCDEF 的 'decorator:' 组里（parser_parse 的 one_group），
    # 不是 dec_exprs（classdef 才用 dec_exprs）。
    kind: int = pymodcls_kind_of_dec(grp_all(fn, "decorator:"))
    ret: str = ""
    if kind != 9:
        # 首参 self/cls 不占调用实参（staticmethod 不跳）。
        skip: int = 1
        if kind == 1:
            skip = 0
        npos: int = 0
        ndef: int = len(fn.defaults)
        i0: int = 0
        while i0 < len(fn.args_info):
            a0: ArgRec = fn.args_info[i0]
            if a0.kind == "arg" or a0.kind == "posonly":
                npos += 1
            i0 += 1
        if npos < skip:
            kind = 9
        params: list[str] = []
        defs: list[str] = []
        pnames: list[str] = []
        kidx: int = 0
        started_kw: int = 0
        has_va: int = 0
        has_kw: int = 0
        i: int = 0
        npos_seen: int = 0
        while i < len(fn.args_info) and kind != 9:
            a: ArgRec = fn.args_info[i]
            k: str = a.kind
            pty: str = "unknown"
            if a.ann.kind != "":
                pty = pymod_ann_ty(a.ann, mod)
            if k == "vararg":
                # R89：*args 建模为 ABI 形参表项 "*<元素类型>"（调用点打包成
                # list[<元素类型>]，与模块内类方法体编译侧 lower_methodargs 的
                # meth_ptlist/meth_bind_args 口径一致）。
                params.append("*" + pty)
                defs.append("")
                pnames.append(a.name)
                has_va = 1
                i += 1
                continue
            if k == "kwarg":
                # R89：**kwargs 建模为 ABI 形参表项 "**<元素类型>"（调用点打包
                # 成 dict[str,<元素类型>]）。
                params.append("**" + pty)
                defs.append("")
                pnames.append(a.name)
                has_kw = 1
                i += 1
                continue
            if npos_seen < skip:
                npos_seen += 1
                i += 1
                continue
            if k == "kwonly":
                # R89：已有 *args 时不再插入 "*" 分隔标记（Python 语义：
                # *args 本身就是位置/仅关键字的分界）。
                if started_kw == 0 and has_va == 0:
                    params.append("*")
                    defs.append("")
                    pnames.append("")
                    started_kw = 1
                params.append(pty)
                pnames.append(a.name)
                denc: str = ""
                if kidx < len(fn.kw_defaults):
                    denc = pymod_default_enc(fn.kw_defaults[kidx])
                defs.append(denc)
                kidx += 1
            else:
                npos_seen += 1
                params.append(pty)
                pnames.append(a.name)
                denc2: str = ""
                if i >= npos - ndef:
                    di: int = i - (npos - ndef)
                    if di >= 0 and di < ndef:
                        denc2 = pymod_default_enc(fn.defaults[di])
                defs.append(denc2)
            i += 1
    params2: list[str] = []
    defs2: list[str] = []
    pnames2: list[str] = []
    ret_ann: str = ""
    if kind != 9:
        params2 = params
        defs2 = defs
        pnames2 = pnames
        rg: list[Node] = maybe_grp(fn, "returns:")
        if len(rg) > 0:
            ret = pymod_ann_ty(rg[0], mod)
        if mn == "__init__":
            # stage0 __init__ 的返回类型恒 None（ctor_sig 用它）。
            ret = IR_NONE
        ret_ann = ret
        if ret == "" and mn != "__init__":
            # R49：未注解返回类型按 stage0 口径从函数体 return 处推断。
            ret = pymodcls_infer_ret(ci, fn, pnames2, params2)
        if (ret == "" or ret == IR_NONE) and mn != "__init__":
            # R52 cover1：含 yield 的方法 = 生成器函数，返回 generator[Y]。
            if pymodcls_has_yield(grp(fn, "body:")) == 1:
                ret = "generator[unknown]"
    else:
        ret = ""
    PM_M_NAME.append(mn)
    PM_M_KIND.append(kind)
    # 槽号必须与 stage0 同序分配：即使方法形态未建模也要 intern（否则后续槽号漂移）。
    skey: str = mn
    if kind == 3:
        skey = "@get:" + mn
    elif kind == 4:
        skey = "@set:" + mn
    elif kind == 5:
        skey = "@del:" + mn
    PM_M_SLOT.append(pymodcls_slot(mod, skey))
    PM_M_PTYS.append(params2)
    PM_M_PNAMES.append(pnames2)
    PM_M_DEFS.append(defs2)
    PM_M_RET.append(ret)
    PM_M_RET_ANN.append(ret_ann)


def pymodcls_imp_ty(ci: int, name: str) -> str:
    # __init__ 里 `self.x = <字面量>` 推出的隐式字段类型（仅推断用）。
    i: int = 0
    while i < len(PM_C_IMFN[ci]):
        if PM_C_IMFN[ci][i] == name:
            return PM_C_IMTY[ci][i]
        i += 1
    return ""


def pymodcls_scan_implicit(ci: int, fn: Node) -> None:
    # R49：stage0 typecheck 对 `self.x = <常量>` 会 add_implicit_field（字段类型=
    # 常量类型）。这里只登记隐式字段类型供方法返回类型推断；**不改**类布局/
    # field 偏移（布局仍按注解字段，避免影响既有 accepted 用例）。
    self_nm: str = "self"
    if len(fn.args_info) > 0:
        self_nm = fn.args_info[0].name
    bs: list[Node] = grp(fn, "body:")
    i: int = 0
    while i < len(bs):
        st: Node = bs[i]
        if st.kind == "LABELED" and st.head == "Assign":
            tg: list[Node] = grp(st, "target:")
            vals: list[Node] = grp(st, "value:")
            if len(tg) == 1 and len(vals) == 1:
                if tg[0].kind == "BIN" and tg[0].head[0:11] == "Attribute(.":
                    base: Node = tg[0].kids[0]
                    if base.kind == "LEAF" and base.head[0:5] == "Name(":
                        if head_args(base.head) == self_nm:
                            attr: str = tg[0].head[11:len(tg[0].head) - 1]
                            enc: str = pymod_default_enc(vals[0])
                            if enc != "" and enc != "x":
                                fty: str = pymod_default_ty(enc)
                                if fty != "" and pymodcls_field_ty(ci, attr) == "":
                                    PM_C_IMFN[ci].append(attr)
                                    PM_C_IMTY[ci].append(fty)
        i += 1


def pymodcls_ty_join(a: str, b: str) -> str:
    # stage0 join 的可见子集：相同类型/unknown 传播/bool+int→int；其余 unknown。
    if a == b:
        return a
    if a == "" or a == "unknown" or b == "" or b == "unknown":
        return "unknown"
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    return "unknown"


def pymodcls_ty_expr(ci: int, env: Env, n: Node) -> str:
    # 方法体表达式的静态类型（stage0 typecheck 的可见子集；推不出返回 unknown）。
    if n.kind == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            if nm == "self" or nm == "cls":
                return PM_C_NAME[ci]
            return "unknown"
        if h[0:9] == "Constant(":
            enc: str = pymod_default_enc(n)
            ty: str = pymod_default_ty(enc)
            if ty == "":
                return "unknown"
            return ty
        return "unknown"
    if n.kind == "SEQ" and n.head == "List":
        et: str = "unknown"
        i: int = 0
        while i < len(n.kids):
            et = pymodcls_ty_join(et, pymodcls_ty_expr(ci, env, n.kids[i]))
            i += 1
        return "list[" + et + "]"
    if n.kind == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) == 1:
            fn0: Node = fk[0]
            if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
                attr: str = fn0.head[11:len(fn0.head) - 1]
                bt: str = pymodcls_ty_expr(ci, env, fn0.kids[0])
                if bt == PM_C_NAME[ci]:
                    r: str = pymodcls_method_ret(ci, attr)
                    if r != "":
                        return r
            if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
                nm: str = head_args(fn0.head)
                if nm == "len" or nm == "int" or nm == "ord" or nm == "abs":
                    return IR_INT
                if nm == "str" or nm == "repr" or nm == "chr" or nm == "format":
                    return IR_STR
                if nm == "bool" or nm == "isinstance" or nm == "callable":
                    return IR_BOOL
                if nm == "float":
                    return IR_FLOAT
                if nm == "print":
                    return IR_NONE
                r2: str = pymodcls_method_ret(ci, nm)
                if r2 != "":
                    return r2
        return "unknown"
    if n.kind != "BIN" and n.kind != "CMP":
        return "unknown"
    h2: str = n.head
    if h2[0:8] == "UnaryOp(":
        op: str = head_args(h2)
        if op == "not":
            return IR_BOOL
        if len(n.kids) != 1:
            return "unknown"
        return pymodcls_ty_expr(ci, env, n.kids[0])
    if h2 == "Compare":
        return IR_BOOL
    if h2[0:7] == "BoolOp(":
        acc: str = ""
        i = 0
        while i < len(n.kids):
            t2: str = pymodcls_ty_expr(ci, env, n.kids[i])
            if acc == "":
                acc = t2
            else:
                acc = pymodcls_ty_join(acc, t2)
            i += 1
        if acc == "":
            return "unknown"
        return acc
    if h2[0:6] == "BinOp(":
        op2: str = head_args(h2)
        if len(n.kids) != 2:
            return "unknown"
        lt: str = pymodcls_ty_expr(ci, env, n.kids[0])
        rt: str = pymodcls_ty_expr(ci, env, n.kids[1])
        if op2 == "/":
            return IR_FLOAT
        if lt == IR_FLOAT or rt == IR_FLOAT:
            return IR_FLOAT
        if lt == "big" or rt == "big":
            return "big"
        if lt == IR_INT or lt == IR_BOOL:
            if rt == IR_INT or rt == IR_BOOL:
                return IR_INT
        return "unknown"
    if h2 == "Subscript":
        bt2: str = pymodcls_ty_expr(ci, env, n.kids[0])
        if bt2 == IR_STR:
            return IR_STR
        et2: str = container_elem_ty(bt2)
        if et2 == "":
            return "unknown"
        return et2
    if h2[0:11] == "Attribute(.":
        attr2: str = h2[11:len(h2) - 1]
        bt3: str = pymodcls_ty_expr(ci, env, n.kids[0])
        if bt3 == PM_C_NAME[ci]:
            fty2: str = pymodcls_field_ty(ci, attr2)
            if fty2 != "":
                return fty2
            ity2: str = pymodcls_imp_ty(ci, attr2)
            if ity2 != "":
                return ity2
        return "unknown"
    return "unknown"


def pymodcls_infer_walk(ci: int, env: Env, stmts: list[Node], rets: list[str]) -> None:
    # 顺序遍历方法体，收集 Return 表达式的类型（stage0 rets_ 口径）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                vals: list[Node] = grp(st, "value:")
                ty: str = "unknown"
                if len(vals) == 1:
                    ty = pymodcls_ty_expr(ci, env, vals[0])
                tg: list[Node] = grp(st, "target:")
                j: int = 0
                while j < len(tg):
                    if tg[j].kind == "LEAF" and tg[j].head[0:5] == "Name(":
                        env.set(head_args(tg[j].head), ty)
                    j += 1
            elif h == "AnnAssign":
                tg2: list[Node] = grp(st, "target:")
                if len(tg2) == 1 and tg2[0].kind == "LEAF" and tg2[0].head[0:5] == "Name(":
                    at: str = pymod_ann_ty(grp(st, "annotation:")[0], PM_C_MOD[ci])
                    env.set(head_args(tg2[0].head), at)
        elif k == "BIN":
            if st.head == "Return":
                rty: str = IR_NONE
                if len(st.kids) > 0:
                    rty = pymodcls_ty_expr(ci, env, st.kids[0])
                rets.append(rty)
        elif k == "IF":
            j2: int = 0
            while j2 < len(st.groups):
                g: Group = st.groups[j2]
                if g.label == "branch(test):":
                    if j2 + 1 < len(st.groups):
                        pymodcls_infer_walk(ci, env, st.groups[j2 + 1].kids, rets)
                    j2 += 2
                elif g.label == "orelse:":
                    pymodcls_infer_walk(ci, env, g.kids, rets)
                    j2 += 1
                else:
                    j2 += 1
        elif k == "WHILE":
            pymodcls_infer_walk(ci, env, grp(st, "body:"), rets)
        elif k == "FOR":
            tg3: list[Node] = grp(st, "target:")
            if len(tg3) == 1 and tg3[0].kind == "LEAF" and tg3[0].head[0:5] == "Name(":
                ity: str = pymodcls_ty_expr(ci, env, grp(st, "iter:")[0])
                et3: str = container_elem_ty(ity)
                if et3 == "":
                    et3 = "unknown"
                env.set(head_args(tg3[0].head), et3)
            pymodcls_infer_walk(ci, env, grp(st, "body:"), rets)
        elif k == "TRY":
            pymodcls_infer_walk(ci, env, grp(st, "body:"), rets)
            j3: int = 0
            while j3 < len(st.groups):
                lab: str = st.groups[j3].label
                if lab[0:7] == "except " or lab == "finally:":
                    pymodcls_infer_walk(ci, env, st.groups[j3].kids, rets)
                j3 += 1
            pymodcls_infer_walk(ci, env, st.elsebody, rets)
        i += 1


def pymodcls_infer_ret(ci: int, fn: Node, pnames: list[str], ptys: list[str]) -> str:
    # stage0 typecheck 的「无返回注解函数：从所有 return 处推断返回类型」
    # （src/typecheck/func.cpp：join(rets)）。无 return → None。
    env: Env = Env()
    if len(fn.args_info) > 0:
        env.set(fn.args_info[0].name, PM_C_NAME[ci])
    i: int = 0
    while i < len(pnames):
        env.set(pnames[i], ptys[i])
        i += 1
    rets: list[str] = []
    pymodcls_infer_walk(ci, env, grp(fn, "body:"), rets)
    if len(rets) == 0:
        return IR_NONE
    acc: str = rets[0]
    i = 1
    while i < len(rets):
        acc = pymodcls_ty_join(acc, rets[i])
        i += 1
    if acc == "":
        return "unknown"
    return acc


def pymodcls_has_yield(stmts: list[Node]) -> int:
    # 生成器方法识别（R52 cover1）：类体里含 yield 的方法在 stage0 typecheck
    # 的返回类型是 generator[Y]（Y = 产出值 join；本子集按 unknown 建模），
    # 而不是「无 return → None」。WeakSet.__iter__ 是 io/weakref 这类模块类
    # 迭代协议的常见形态（`for x in ws` / `list(ws)` 依赖它）。
    i: int = 0
    while i < len(stmts):
        n: Node = stmts[i]
        if n.kind == "FUNCDEF" or n.kind == "LAMBDA":
            i += 1
            continue
        if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom"):
            return 1
        j: int = 0
        while j < len(n.groups):
            if pymodcls_has_yield(n.groups[j].kids) == 1:
                return 1
            j += 1
        if pymodcls_has_yield(n.kids) == 1:
            return 1
        i += 1
    return 0


# ── 动态属性类判定（needs_dict）─────────────────────────────────
# stage0 typecheck 在类方法里遇到**非字面量属性名**的 setattr/getattr/
# hasattr/delattr（接收者是方法首参 self）时给该类置 needs_dict：实例布局
# 追加动态 dict 槽。stdlib/argparse.py 的 Namespace 就是这种形态
# （setattr(self, k, kwargs[k])）。导入方只有源码 AST：这里按同一形态判定，
# 让这类实例的属性读/写、反射内建与 vars 走运行期动态表。
# 只认「非字面量名 + self 接收者」：字面量缺字段的形态不在这里判定，避免把
# 只有隐式字段的类误判成动态类（读隐式字段会静默取 0）。
def pymodcls_dyn_name_literal(n: Node) -> int:
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if len(inner) > 1 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return 1
    return 0


def pymodcls_dyn_call_self(self_nm: str, n: Node) -> int:
    # 子树里是否有 setattr/getattr/hasattr/delattr(self, <非字面量名>, ...)。
    if n.kind == "CALL":
        fg: list[Node] = maybe_grp(n, "func:")
        ag: list[Node] = maybe_grp(n, "args:")
        if len(fg) == 1 and fg[0].kind == "LEAF" and fg[0].head[0:5] == "Name(":
            cnm: str = head_args(fg[0].head)
            if (cnm == "setattr" or cnm == "getattr" or cnm == "hasattr" or
                    cnm == "delattr") and len(ag) >= 2:
                r0: Node = ag[0]
                if r0.kind == "LEAF" and r0.head[0:5] == "Name(":
                    if head_args(r0.head) == self_nm:
                        if pymodcls_dyn_name_literal(ag[1]) == 0:
                            return 1
    i: int = 0
    while i < len(n.kids):
        if pymodcls_dyn_call_self(self_nm, n.kids[i]) == 1:
            return 1
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if pymodcls_dyn_call_self(self_nm, n.groups[i].kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0


def pymodcls_dyn_scan_class(ci: int) -> int:
    # 类定义里任一方法命中「self + 非字面量反射名」→ 动态属性类。
    if ci >= len(PM_C_NODE):
        return 0
    st: Node = PM_C_NODE[ci]
    body: list[Node] = grp(st, "body:")
    i: int = 0
    while i < len(body):
        b: Node = body[i]
        if b.kind == "FUNCDEF":
            self_nm: str = "self"
            if len(b.args_info) > 0:
                self_nm = b.args_info[0].name
            if pymodcls_dyn_call_self(self_nm, b) == 1:
                return 1
        i += 1
    return 0


def pymodcls_chain(ci: int) -> list[int]:
    # 基类链（根基类在前），layout 字段序 = 根->派生。
    rev: list[int] = []
    cur: int = ci
    while cur >= 0:
        rev.append(cur)
        if PM_C_BASE[cur] == "":
            break
        cur = pymodcls_find(pymodcls_key(PM_C_MOD[ci], PM_C_BASE[cur]))
    out: list[int] = []
    i: int = len(rev) - 1
    while i >= 0:
        out.append(rev[i])
        i -= 1
    return out


def pymodcls_scan_body(ci: int, st: Node) -> None:
    bs: list[Node] = grp(st, "body:")
    ms: int = len(PM_M_NAME)
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                PM_C_BAD[ci] = 1
            else:
                ft: str = pymod_ann_ty(grp(b, "annotation:")[0], PM_C_MOD[ci])
                PM_C_FNAMES[ci].append(head_args(tg.head))
                PM_C_FTYS[ci].append(ft)
        elif b.kind == "FUNCDEF":
            pymodcls_scan_method(ci, b)
            if head_args(b.head) == "__init__":
                pymodcls_scan_implicit(ci, b)
        elif b.kind == "LEAF" and b.head == "Pass":
            pass
        elif b.kind == "LEAF" and b.head[0:9] == "Constant(":
            # 类体文档字符串（表达式语句）不影响布局/方法表。
            pass
        elif b.kind == "BIN" and b.head == "ExprStmt":
            # 类体表达式语句（文档字符串等）：不影响布局/方法表。
            pass
        else:
            # 类体其它语句（字段默认值以外的表达式/赋值等）未建模。
            PM_C_BAD[ci] = 1
        j += 1
    PM_C_MN[ci] = len(PM_M_NAME) - ms
