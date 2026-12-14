# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymodcls.py —— R48 新增段（纯 Python stdlib 模块类：布局/方法表/降级）。
# 顺序契约：lower_pymod.py → lower_pymodcls.py → lower_natcls.py → lower_expr.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def pymodcls_scan(mod: str, stmts: list[Node]) -> None:
    # 入口（pymod_extract 在登记类名后调用）：先建类表，再逐类抽方法/字段。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "CLASSDEF":
            nm: str = head_args(st.head)
            ci: int = len(PM_C_KEY)
            PM_C_KEY.append(pymodcls_key(mod, nm))
            PM_C_MOD.append(mod)
            PM_C_NAME.append(nm)
            base: str = ""
            bad: int = 0
            exc: int = 0
            nk: int = len(st.kids)
            k: int = 0
            while k < nk:
                b: Node = st.kids[k]
                if b.kind == "LEAF" and b.head[0:5] == "Name(":
                    bn: str = head_args(b.head)
                    if pymodcls_find(pymodcls_key(mod, bn)) >= 0:
                        if base != "":
                            bad = 1
                        base = bn
                    elif is_exc_name(bn) == 1:
                        exc = 1
                    else:
                        bad = 1
                else:
                    bad = 1
                k += 1
            PM_C_BASE.append(base)
            PM_C_BAD.append(bad)
            PM_C_EXC.append(exc)
            PM_C_RICH.append(0)
            PM_C_DYN.append(0)
            PM_C_NODE.append(st)
            PM_C_FBASE.append(0)
            PM_C_FNAMES.append([])
            PM_C_FTYS.append([])
            PM_C_MS.append(len(PM_M_NAME))
            PM_C_MN.append(0)
            PM_C_IMFN.append([])
            PM_C_IMTY.append([])
        i += 1
    # 第二遍：类体（方法槽按类定义序 + 方法书写序分配，与 stage0 typecheck 一致）
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "CLASSDEF":
            ci2: int = pymodcls_find(pymodcls_key(mod, head_args(st.head)))
            if ci2 >= 0:
                # 方法表按类定义序连续追加：起点必须在第二遍（逐类扫描时）确定。
                PM_C_MS[ci2] = len(PM_M_NAME)
                pymodcls_scan_body(ci2, st)
        i += 1
    pymodcls_finalize()


def pymodcls_finalize() -> None:
    # 基类链收尾：异常传播、字段数前缀、富异常判定、类型名索引。
    i: int = 0
    while i < len(PM_C_KEY):
        if PM_C_BASE[i] != "":
            bi: int = pymodcls_find(pymodcls_key(PM_C_MOD[i], PM_C_BASE[i]))
            if bi < 0:
                PM_C_BAD[i] = 1
            else:
                if PM_C_EXC[bi] == 1:
                    PM_C_EXC[i] = 1
                if PM_C_BAD[bi] == 1:
                    PM_C_BAD[i] = 1
                PM_C_FBASE[i] = PM_C_FBASE[bi] + len(PM_C_FNAMES[bi])
        if PM_C_EXC[i] == 1:
            if len(PM_C_FNAMES[i]) > 0 or PM_C_MN[i] > 0:
                PM_C_RICH[i] = 1
        # 类型名索引：同名类来自不同模块时标记为歧义（-2），使用时 fail-closed。
        nm: str = PM_C_NAME[i]
        j: int = 0
        found: int = 0
        while j < len(PM_TY_NAME):
            if PM_TY_NAME[j] == nm:
                found = 1
                if PM_TY_CI[j] != i:
                    PM_TY_CI[j] = -2
            j += 1
        if found == 0:
            PM_TY_NAME.append(nm)
            PM_TY_CI.append(i)
        i += 1
    # 动态属性类判定（全类表/方法表就绪后逐类扫 AST）。
    i = 0
    while i < len(PM_C_DYN):
        if PM_C_BAD[i] == 0:
            PM_C_DYN[i] = pymodcls_dyn_scan_class(i)
        i += 1


# ── 查询 ───────────────────────────────────────────────────────────
def pymodcls_by_ty(ty: str) -> int:
    i: int = 0
    while i < len(PM_TY_NAME):
        if PM_TY_NAME[i] == ty:
            return PM_TY_CI[i]
        i += 1
    return -1


def pymodcls_is_ty(ty: str) -> int:
    if pymodcls_by_ty(ty) >= 0:
        return 1
    return 0


def pymodcls_is_exc_ty(ty: str) -> int:
    ci: int = pymodcls_by_ty(ty)
    if ci >= 0 and PM_C_EXC[ci] == 1:
        return 1
    return 0


def pymodcls_method_row(ci: int, name: str) -> int:
    # 沿单继承链找方法（子类覆盖优先）；kind 过滤由调用方做。
    cur: int = ci
    while cur >= 0:
        k: int = PM_C_MS[cur]
        e: int = PM_C_MS[cur] + PM_C_MN[cur]
        while k < e:
            if PM_M_NAME[k] == name:
                return k
            k += 1
        if PM_C_BASE[cur] == "":
            return -1
        cur = pymodcls_find(pymodcls_key(PM_C_MOD[ci], PM_C_BASE[cur]))
    return -1


def pymodcls_ctor_row(ci: int) -> int:
    r: int = pymodcls_method_row(ci, "__init__")
    if r < 0:
        return -1
    if PM_M_KIND[r] != 0:
        return -2
    return r


def pymodcls_field_off(ci: int, name: str) -> int:
    # 字段偏移：基类字段在前；返回字节偏移（stage0 布局 = 8*(1+字段下标)）。
    cur: int = ci
    while cur >= 0:
        i: int = 0
        while i < len(PM_C_FNAMES[cur]):
            if PM_C_FNAMES[cur][i] == name:
                return 8 * (1 + PM_C_FBASE[cur] + i)
            i += 1
        if PM_C_BASE[cur] == "":
            return -1
        cur = pymodcls_find(pymodcls_key(PM_C_MOD[ci], PM_C_BASE[cur]))
    return -1


def pymodcls_field_ty(ci: int, name: str) -> str:
    cur: int = ci
    while cur >= 0:
        i: int = 0
        while i < len(PM_C_FNAMES[cur]):
            if PM_C_FNAMES[cur][i] == name:
                return PM_C_FTYS[cur][i]
            i += 1
        if PM_C_BASE[cur] == "":
            return ""
        cur = pymodcls_find(pymodcls_key(PM_C_MOD[ci], PM_C_BASE[cur]))
    return ""


def pymodcls_method_ret(ci: int, name: str) -> str:
    r: int = pymodcls_method_row(ci, name)
    if r < 0:
        return ""
    return PM_M_RET[r]


def pymodcls_exc_lookup(mod: str, member: str) -> int:
    ci: int = pymodcls_of_attr(mod, member)
    if ci < 0:
        return -1
    if PM_C_EXC[ci] != 1 or PM_C_RICH[ci] == 1 or PM_C_BAD[ci] == 1:
        return -1
    return ci


def pymodcls_exc_name_of_binding(nm: str) -> str:
    # R89：from-import 绑定的**模块异常类**名（`from urllib.error import
    # URLError` -> "URLError"）：except/raise 的按名匹配口径与 Attribute
    # 形式一致（运行期 pa_exc_register 登记的是类原名），与是否富异常无关。
    r: int = pymod_from_row(nm)
    if r < 0 or PY_FROM_KIND[r] != 3:
        return ""
    ci: int = pymodcls_of_attr(PY_FROM_MOD[r], PY_FROM_MEM[r])
    if ci < 0:
        return ""
    if PM_C_EXC[ci] != 1 or PM_C_BAD[ci] == 1:
        return ""
    return PM_C_NAME[ci]


# ── 降级：实参绑定（stage0 bind_args 同口径）──────────────────────
def pymodcls_bind_args(m: IrMod, f: IrFn, env: Env, n: Node,
                       params: list[str], defs: list[str], pnames: list[str],
                       diag: str) -> list[int]:
    # R89：变长模块类方法（*args/**kwargs）走标准 meth_bind_args（stage0
    # bind_args 同口径：位置/仅关键字在前，*args 打包表、**kwargs 字典在后）。
    # 无变长的旧路径保持原样（IR 逐字节不变）。
    has_va: int = 0
    has_kw: int = 0
    npos_fixed: int = 0
    seen_star: int = 0
    i0: int = 0
    while i0 < len(params):
        p0: str = params[i0]
        # 注意：单独的 "*" 是**仅关键字分隔标记**（不是 *args）。
        if p0 == "*":
            seen_star = 1
            i0 += 1
            continue
        if p0[0:1] == "*" and p0[1:2] != "*":
            has_va = 1
            seen_star = 1
        elif p0[0:2] == "**":
            has_kw = 1
            seen_star = 1
        elif seen_star == 0:
            npos_fixed += 1
        i0 += 1
    if has_va == 1 or has_kw == 1:
        return pymodcls_bind_args_var(m, f, env, n, params, defs, pnames,
                                       diag, has_va, has_kw, npos_fixed)
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab[0:8] == "keyword " and lab != "args:":
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    npos: int = 0
    while npos < len(params):
        if params[npos] == "*":
            break
        npos += 1
    if len(args) > npos:
        unsup(diag + ": positional argument count mismatch")
    vals: list[int] = []
    hasv: list[int] = []
    i = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        i += 1
    # Pass A1：位置实参按书写顺序求值（coerce 到形参类型）。
    pos: int = 0
    while pos < len(args):
        pty: str = params[pos]
        exp_pd: str = m.expect
        m.expect = pty
        aty: str = expr_type(m, env, args[pos])
        av: int = gen_expr(m, f, env, args[pos])
        m.expect = exp_pd
        # R82 535：unknown 形参也必须 coerce（float 实参要 pa_any_from_f64
        # 装箱，否则 double 位模式会当整数传进 unknown 域）；非 float 直通。
        if aty != pty:
            av = coerce(m, f, av, aty, pty)
        vals[pos] = av
        hasv[pos] = 1
        pos += 1
    # Pass A2：关键字实参按书写顺序求值。
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        k2: int = 0
        while k2 < len(params):
            if params[k2] != "*":
                if k2 < len(pnames) and pnames[k2] == kw_name[j]:
                    pi = k2
            k2 += 1
        if pi < 0:
            unsup(diag + ": unknown keyword argument " + kw_name[j])
        if hasv[pi] == 1:
            unsup(diag + ": duplicate argument " + kw_name[j])
        pty2: str = params[pi]
        exp_pd2: str = m.expect
        m.expect = pty2
        aty2: str = expr_type(m, env, kw_node[j])
        av2: int = gen_expr(m, f, env, kw_node[j])
        m.expect = exp_pd2
        if aty2 != pty2:
            av2 = coerce(m, f, av2, aty2, pty2)
        vals[pi] = av2
        hasv[pi] = 1
        j += 1
    # Pass B：缺省按形参序补 const（stage0 bind_args 第二遍）。
    argv: list[int] = []
    i = 0
    while i < len(params):
        pty3: str = params[i]
        if pty3 == "*":
            i += 1
            continue
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pty3, defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pnames[i] + ")")
        argv.append(vals[i])
        i += 1
    return argv


def pymodcls_bind_args_var(m: IrMod, f: IrFn, env: Env, n: Node,
                           params: list[str], defs: list[str], pnames: list[str],
                           diag: str, has_va: int, has_kw: int,
                           npos_fixed: int) -> list[int]:
    # R89：变长模块类方法的实参绑定（stage0 bind_args 同口径）：
    #   * 位置/仅关键字形参按源码序绑定（缺省按形参序补 const）；
    #   * 多余的位置实参打包进 *args 的 list[T]（未收到实参也要传空表）；
    #   * 未知关键字实参进 **kwargs 的 dict[str,T]（未收到也要传空字典）；
    #   * 出参数序 = **源码序**（pos -> *args -> kwonly -> **kwargs）：模块类
    #     方法体由本编译器按源码序编译（lower_decl.abi_param_names），调用点
    #     必须与之一致；stage0 的 pos->kwonly->*args->kwargs 只用于 canonical。
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab[0:8] == "keyword " and lab != "args:" and lab != "keyword **:":
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    # 形参表分段：位置/仅关键字（源码序）、*args、**kwargs。
    pos_params: list[str] = []
    pos_defs: list[str] = []
    pos_names: list[str] = []
    vty: str = "unknown"
    kty: str = "unknown"
    i = 0
    while i < len(params):
        p: str = params[i]
        if p == "*":
            i += 1
            continue
        if p[0:1] == "*" and p[1:2] == "*":
            kty = p[2:]
            if kty == "":
                kty = "unknown"
        elif p[0:1] == "*":
            vty = p[1:]
            if vty == "":
                vty = "unknown"
        else:
            pos_params.append(p)
            if i < len(defs):
                pos_defs.append(defs[i])
            else:
                pos_defs.append("")
            if i < len(pnames):
                pos_names.append(pnames[i])
            else:
                pos_names.append("")
        i += 1
    npos: int = npos_fixed
    vals: list[int] = []
    hasv: list[int] = []
    i = 0
    while i < len(pos_params):
        vals.append(-1)
        hasv.append(0)
        i += 1
    # 位置实参：先填满固定位置形参，其余进 *args 打包表。
    pos: int = 0
    vlist: int = -1
    lty: str = "list[" + vty + "]"
    while pos < len(args):
        a: Node = args[pos]
        if pos < npos:
            pty: str = pos_params[pos]
            exp_d: str = m.expect
            m.expect = pty
            aty: str = expr_type(m, env, a)
            av: int = gen_expr(m, f, env, a)
            m.expect = exp_d
            if aty != pty:
                av = coerce(m, f, av, aty, pty)
            vals[pos] = av
            hasv[pos] = 1
            pos += 1
            continue
        if has_va == 1:
            exp_v: str = m.expect
            m.expect = vty
            aty_v: str = expr_type(m, env, a)
            av_v: int = gen_expr(m, f, env, a)
            m.expect = exp_v
            vlist = pymod_va_arg(m, f, vlist, av_v, aty_v, vty)
            pos += 1
            continue
        unsup(diag + ": too many positional arguments")
    # 关键字实参：按名字绑到形参；未绑定的进 **kwargs。
    kwd: int = -1
    kdty: str = "dict[str, " + kty + "]"
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        k2: int = 0
        while k2 < len(pos_params):
            if k2 < len(pos_names) and pos_names[k2] == kw_name[j]:
                pi = k2
                break
            k2 += 1
        if pi >= 0:
            if hasv[pi] == 1:
                unsup(diag + ": duplicate argument " + kw_name[j])
            pty2: str = pos_params[pi]
            exp_d2: str = m.expect
            m.expect = pty2
            aty2: str = expr_type(m, env, kw_node[j])
            av2: int = gen_expr(m, f, env, kw_node[j])
            m.expect = exp_d2
            if aty2 != pty2:
                av2 = coerce(m, f, av2, aty2, pty2)
            vals[pi] = av2
            hasv[pi] = 1
            j += 1
            continue
        if has_kw == 1:
            if kwd < 0:
                kwd = pymod_kw_empty(m, f, kdty, kty)
            kty_a: str = expr_type(m, env, kw_node[j])
            kv: int = gen_expr(m, f, env, kw_node[j])
            kv = coerce(m, f, kv, kty_a, kty)
            kstr: int = e_const_str(m, f, intern_str(m, kw_name[j]))
            e_call_rt_void(m, f, "pa_dict_set", [kwd, kstr, kv])
            j += 1
            continue
        unsup(diag + ": unknown keyword argument " + kw_name[j])
    # 缺省按形参序补 const（stage0 bind_args 第二遍），再按源码序输出：
    # pos -> *args -> kwonly -> **kwargs。
    argv: list[int] = []
    i = 0
    while i < npos:
        if hasv[i] == 0:
            if i < len(pos_defs) and pos_defs[i] != "":
                if pos_defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pos_params[i], pos_defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pos_names[i] + ")")
        argv.append(vals[i])
        i += 1
    if has_va == 1:
        if vlist < 0:
            vlist = pymod_va_empty(m, f, vty)
        argv.append(vlist)
    while i < len(pos_params):
        if hasv[i] == 0:
            if i < len(pos_defs) and pos_defs[i] != "":
                if pos_defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pos_params[i], pos_defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pos_names[i] + ")")
        argv.append(vals[i])
        i += 1
    if has_kw == 1:
        if kwd < 0:
            kwd = pymod_kw_empty(m, f, kdty, kty)
        argv.append(kwd)
    return argv


def pymod_kw_empty(m: IrMod, f: IrFn, kdty: str, kty: str) -> int:
    # **kwargs 打包字典（无实参也要传空字典；stage0 bind_args 的 kwargs 口径）。
    d1: int = e_const_int(m, f, 1)
    d2: int = e_const_int(m, f, 1)
    d3: int = e_const_int(m, f, own_kind_of(kty))
    dm1: int = e_const_int(m, f, -1)
    dm2: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
    rc_temp_push(m, f, d)
    return d


def rc_method_result(m: IrMod, f: IrFn, v: int, ret: str) -> None:
    # stage0 def_heap：用户调用返回的确定堆值进临时栈并登记 fresh；unknown 走
    # 保守 RcTempUnknown（不进 fresh）。
    if ret == "unknown":
        rc_temp_push_unknown(m, f, v)
        return
    if is_heap(ret):
        rc_temp_push(m, f, v)


# ── 降级：构造 / 方法 / 属性 ───────────────────────────────────────
def pymodcls_ctor_ty(ci: int) -> str:
    row: int = pymodcls_ctor_row(ci)
    if row < 0:
        if row == -2:
            unsup("module class " + PM_C_NAME[ci] + ": __init__ kind not modeled")
        return pymod_ftype([], [], IR_NONE)
    return pymod_ftype(PM_M_PTYS[row], PM_M_DEFS[row], IR_NONE)


def pymodcls_construct(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    ci: int = pymodcls_of_attr(mod, member)
    if ci < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    if PM_C_BAD[ci] == 1:
        unsup("module class " + mod + "." + member + " (类形态未建模)")
    if PM_C_EXC[ci] == 1 and PM_C_RICH[ci] == 0:
        unsup("module exception class " + mod + "." + member +
              " as value (异常值构造未建模)")
    fty: str = pymodcls_ctor_ty(ci)
    sym: str = pymodcls_symbol(mod, member)
    gi: int = gadd(m, sym, fty)
    callee: int = e_load_global(m, f, gi, fty)
    params: list[str] = []
    defs: list[str] = []
    pnames: list[str] = []
    row: int = pymodcls_ctor_row(ci)
    if row >= 0:
        params = PM_M_PTYS[row]
        defs = PM_M_DEFS[row]
        pnames = PM_M_PNAMES[row]
    diag: str = "module class " + mod + "." + member
    argv: list[int] = pymodcls_bind_args(m, f, env, n, params, defs, pnames, diag)
    v: int = pymod_call_value(m, f, callee, argv, PM_C_NAME[ci])
    rc_temp_push(m, f, v)
    return v


def pymodcls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: int, attr: str) -> int:
    row: int = pymodcls_method_row(ci, attr)
    if row < 0:
        unsup("module class " + PM_C_NAME[ci] + " has no method " + attr)
    kind: int = PM_M_KIND[row]
    if kind == 1 or kind == 2:
        return pymodcls_static_call(m, f, env, n, fn0, ci, attr)
    if kind != 0:
        unsup("module class " + PM_C_NAME[ci] + "." + attr + " is not a method")
    ret: str = PM_M_RET[row]
    if ret == "":
        unsup("module class " + PM_C_NAME[ci] + "." + attr +
              " return type not annotated (inference not modeled)")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    diag: str = "module class " + PM_C_NAME[ci] + "." + attr
    more: list[int] = pymodcls_bind_args(m, f, env, n, PM_M_PTYS[row],
                                        PM_M_DEFS[row], PM_M_PNAMES[row], diag)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    res: int = e_vcall(m, f, PM_M_SLOT[row], ret, argv)
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_instance_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: int) -> int:
    # 模块类实例当函数调用：r() → vcall __call__（stage0 对 TyKind::Class 的
    # 调用走方法槽；ret 由 R49 的返回类型推断给出，未建模则 fail-closed）。
    row: int = pymodcls_method_row(ci, "__call__")
    if row < 0:
        unsup("module class " + PM_C_NAME[ci] + " has no __call__")
    if PM_M_KIND[row] != 0:
        unsup("module class " + PM_C_NAME[ci] + ".__call__ kind not modeled")
    ret: str = PM_M_RET[row]
    if ret == "":
        unsup("module class " + PM_C_NAME[ci] + ".__call__ return type not annotated")
    recv: int = gen_expr(m, f, env, fn0)
    diag: str = "module class " + PM_C_NAME[ci] + ".__call__"
    more: list[int] = pymodcls_bind_args(m, f, env, n, PM_M_PTYS[row],
                                        PM_M_DEFS[row], PM_M_PNAMES[row], diag)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    res: int = e_vcall(m, f, PM_M_SLOT[row], ret, argv)
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_prop_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    row: int = pymodcls_method_row(ci, attr)
    if row < 0:
        unsup("module class " + PM_C_NAME[ci] + " has no attribute " + attr)
    if PM_M_KIND[row] != 3:
        unsup("module class " + PM_C_NAME[ci] + "." + attr +
              " is not a readable property")
    ret: str = PM_M_RET[row]
    if ret == "":
        unsup("module class property " + PM_C_NAME[ci] + "." + attr +
              " return type not annotated (inference not modeled)")
    recv: int = gen_expr(m, f, env, n.kids[0])
    res: int = e_vcall(m, f, PM_M_SLOT[row], ret, [recv])
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_field_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    fty: str = pymodcls_field_ty(ci, attr)
    if fty == "":
        unsup("module class " + PM_C_NAME[ci] + " has no field " + attr)
    off: int = pymodcls_field_off(ci, attr)
    if off < 0:
        unsup("module class " + PM_C_NAME[ci] + " field " + attr + " layout not modeled")
    base: int = gen_expr(m, f, env, n.kids[0])
    return e_field_get(m, f, base, off, fty)


def pymodcls_field_set(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                       ci: int, attr: str) -> None:
    fty: str = pymodcls_field_ty(ci, attr)
    if fty == "":
        unsup("module class " + PM_C_NAME[ci] + " has no field " + attr)
    off: int = pymodcls_field_off(ci, attr)
    if off < 0:
        unsup("module class " + PM_C_NAME[ci] + " field " + attr + " layout not modeled")
    base: int = gen_expr(m, f, env, tg.kids[0])
    v2: int = coerce(m, f, v, vty, fty)
    store_field(m, f, fty, base, off, v2, fty)


def pymodcls_dyn_get(m: IrMod, f: IrFn, env: Env, n: Node, attr: str) -> int:
    # 动态属性类实例读运行期 dict（stage0 expr_assign.cpp：静态字段查不到且
    # 类 needs_dict 时落 AttrGet）。借用返回、静态类型 unknown，不登记临时栈。
    base: int = gen_expr(m, f, env, n.kids[0])
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [base, reflect_name_const(m, f, attr), e_const_int(m, f, 0)])


def pymodcls_dyn_set(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                     attr: str) -> None:
    # 动态属性类实例写运行期 dict（stage0 expr_assign_target.cpp 的 AttrSet）：
    # float 先装箱进 unknown，dict 自己 retain 新值。
    base: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_attr_set",
                   [base, reflect_name_const(m, f, attr), bv])


def pymodcls_attr_ty(ci: int, attr: str) -> str:
    # 属性/字段的静态类型（expr_type 用）：property 优先，其次字段。
    row: int = pymodcls_method_row(ci, attr)
    if row >= 0 and PM_M_KIND[row] == 3:
        if PM_M_RET[row] == "":
            unsup("module class property " + PM_C_NAME[ci] + "." + attr +
                  " return type not annotated (inference not modeled)")
        return PM_M_RET[row]
    ft: str = pymodcls_field_ty(ci, attr)
    if ft != "":
        return ft
    if PM_C_DYN[ci] == 1:
        # 动态属性类：静态表查不到的名字在运行期 dict 里，静态类型 unknown。
        return "unknown"
    unsup("module class " + PM_C_NAME[ci] + " has no attribute " + attr)
    return ""


def pymodcls_dunder_str_v(m: IrMod, f: IrFn, recv: int, ty: str,
                          dunder: str) -> int:
    # stage0 convert_to(Class→Str)/print_value(Class)：vcall __str__/__repr__
    # （槽来自模块方法表），返回新堆串 → rc_temp（fresh 口径，写槽 take）。
    # R56 covunk：接收已求值的 recv（print 参数先求值再按类型分派）。
    ci: int = pymodcls_by_ty(ty)
    row: int = pymodcls_method_row(ci, dunder)
    if row < 0:
        unsup("module class " + ty + " has no " + dunder)
    if PM_M_KIND[row] != 0:
        unsup("module class " + ty + "." + dunder + " kind not modeled")
    if PM_M_RET[row] != IR_STR:
        unsup("module class " + ty + "." + dunder + " return type not str")
    res: int = e_vcall(m, f, PM_M_SLOT[row], IR_STR, [recv])
    rc_temp_push(m, f, res)
    return res


def pymodcls_dunder_str(m: IrMod, f: IrFn, env: Env, arg: Node, ty: str,
                        dunder: str) -> int:
    recv: int = gen_expr(m, f, env, arg)
    return pymodcls_dunder_str_v(m, f, recv, ty, dunder)


def pymodcls_one_dunder(m: IrMod, f: IrFn, recv: int, ty: str,
                        dunder: str) -> int:
    # 模块类的单个 dunder（__str__ / __repr__）：已求值的接收者 + vcall 槽；
    # 返回新堆串（rc_temp 口径）。-1 = 该类没有这个 dunder（调用方回退）。
    ci: int = pymodcls_by_ty(ty)
    if ci < 0:
        return -1
    row: int = pymodcls_method_row(ci, dunder)
    if row < 0 or PM_M_KIND[row] != 0 or PM_M_RET[row] != IR_STR:
        return -1
    res: int = e_vcall(m, f, PM_M_SLOT[row], IR_STR, [recv])
    rc_temp_push(m, f, res)
    return res


def pymodcls_exc_of_node(e: Node) -> str:
    # 模块异常类节点（Attribute mod.Exc）→ IR 里的异常名（类原名）；否则 ""。
    if e.kind != "BIN" or e.head[0:11] != "Attribute(.":
        return ""
    mod: str = pymod_node_module(e.kids[0])
    if mod == "":
        return ""
    member: str = e.head[11:len(e.head) - 1]
    # R89：except/raise 的**按名匹配**只看运行期登记的异常名（pa_exc_register
    # 登记的是类原名），与该异常类是否「富」（有字段/方法）无关。富异常类
    # （如 urllib.error.URLError(OSError)，带 reason 字段与 __str__）同样按
    # 名字匹配 —— 此前按「扁平异常」口径过滤，把富模块异常类判成不支持。
    ci: int = pymodcls_of_attr(mod, member)
    if ci < 0:
        return ""
    if PM_C_EXC[ci] != 1 or PM_C_BAD[ci] == 1:
        return ""
    return PM_C_NAME[ci]


# ── issubclass（R49）：模块类在 typecheck 期按继承链常量折叠（无运行期调用）──
def pymodcls_ref_key(n: Node) -> str:
    # 类引用节点 → 模块类键 "mod.Cls"；非模块类引用返回 ""。
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        modr: str = pymod_node_module(n.kids[0])
        if modr == "":
            return ""
        memr: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(modr, memr) >= 0:
            return pymodcls_key(modr, memr)
        return ""
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        nmr: str = head_args(n.head)
        fr: int = pymod_from_row(nmr)
        if fr >= 0 and PY_FROM_KIND[fr] == 3:
            return pymodcls_key(PY_FROM_MOD[fr], PY_FROM_MEM[fr])
    return ""


def pymodcls_issubclass(k1: str, k2: str) -> int:
    # 沿单继承链（PM_C_BASE）上溯；同键即 True。
    cur: str = k1
    while 1:
        if cur == k2:
            return 1
        ci: int = pymodcls_find(cur)
        if ci < 0:
            unsup("issubclass 类未建模: " + cur)
        if PM_C_BASE[ci] == "":
            return 0
        if PM_C_BAD[ci] == 1:
            unsup("issubclass 基类形态未建模: cur")
        cur = pymodcls_key(PM_C_MOD[ci], PM_C_BASE[ci])
    return 0


def gen_issubclass(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 typecheck 对两个类对象的 issubclass 常量折叠成 const bool；
    # 只建模纯 Python 模块类（用户类继承本子集未建模）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("issubclass argument count")
    left_type: str = type_name_of_expr(m, env, args[0])
    right_type: str = type_name_of_expr(m, env, args[1])
    if args[1].head == "Name(object)":
        right_type = "object"
    if left_type != "" and right_type != "":
        gen_expr(m, f, env, args[0])
        if args[1].head != "Name(object)":
            gen_expr(m, f, env, args[1])
        if left_type == right_type or right_type == "object" or (left_type == "bool" and right_type == "int"):
            return e_const_bool(m, f, 1)
        return e_const_bool(m, f, 0)
    k1: str = pymodcls_ref_key(args[0])
    k2: str = pymodcls_ref_key(args[1])
    # R71 B06：用户类对象目标（静态 class / 类对象值）按 MRO 常量折叠。
    u1: str = class_ref_name(m, env, args[0])
    u2: str = class_ref_name(m, env, args[1])
    if u1 != "" and u2 != "":
        if u1 == u2:
            return e_const_bool(m, f, 1)
        c1i: int = cls_find(u1)
        c2i: int = cls_find(u2)
        if c1i >= 0 and c2i >= 0:
            return e_const_bool(m, f, mi_mro_has(CLASSES[c1i].mro, c2i))
    # R89：两边都是异常类值（内建异常名 / 自定义异常类 / 持有类值的变量）→
    # 运行期按名字判父子（stage0 builtin_reflect.cpp 的 ExcSubclass 分支；
    # 名字面含 __main__.MyErr 这类限定名，运行期取末段走 pa_exc_register 链）。
    t1x: str = class_val_ty(m, env, args[0])
    t2x: str = class_val_ty(m, env, args[1])
    if t1x[0:5] == "type[" and t2x[0:5] == "type[":
        n1x: str = t1x[5:len(t1x) - 1]
        n2x: str = t2x[5:len(t2x) - 1]
        e1x: int = 0
        if is_exc_name(n1x) == 1:
            e1x = 1
        elif cls_find(n1x) >= 0 and CLASSES[cls_find(n1x)].is_exc == 1:
            e1x = 1
        e2x: int = 0
        if is_exc_name(n2x) == 1:
            e2x = 1
        elif cls_find(n2x) >= 0 and CLASSES[cls_find(n2x)].is_exc == 1:
            e2x = 1
        if e1x == 1 and e2x == 1:
            a1x: int = gen_expr(m, f, env, args[0])
            a2x: int = gen_expr(m, f, env, args[1])
            return e_call_rt(m, f, "pa_exc_subclass", IR_BOOL, [a1x, a2x])
    if k1 == "" or k2 == "":
        unsup("issubclass 参数未建模（非模块类）")
    return e_const_bool(m, f, pymodcls_issubclass(k1, k2))
# 只读取安装中受支持的绑定；不把用户输入当库名、路径或汇编操作数。
# 类型和符号取自声明 AST，CABI_LINKS 则贯穿本次 build 的整个模块闭包。
# R88：内建白名单只管「stdlib 里的 .cpya」；项目自带的 .cpya 走源文件同目录，
# 不需要进白名单（C++ load_cpya 也是 source_dir → include_dirs → cwd 顺序）。
CABI_MODULES: list[str] = ["_curlc", "_tempfilec", "_shutilc", "zlib", "cblas"]
CABI_LIBS: list[str] = ["curl", "z", "openblas"]
CABI_GLUE: list[str] = ["curl_glue.c", "tempfile_glue.c", "shutil_glue.c", "gzip_glue.c"]
CABI_LINKS: list[str] = []
CABI_ALIASES: list[str] = []
CABI_NAMES: list[str] = []
CABI_SIGS: list[str] = []
CABI_VALUES: list[str] = []
CABI_VARARGS: list[int] = []
CABI_PNAMES: list[str] = []
# R89 scalar/ptr：函数返回 ptr[T] 的 T 文本（sig 首字符 P 时用）。
CABI_RET_ELEMS: list[str] = []
CABI_VARS: list[str] = []
CABI_VAR_POOL: list[str] = []
CABI_STRUCTS: list[str] = []
CABI_RETS: list[str] = []


def cabi_var_pool() -> list[str]:
    # extern var 池交给 asm（IR dump 不含该表；与 lower_big_pool 同口径）。
    return CABI_VAR_POOL


def cabi_load_extern(m: IrMod, f: IrFn, enc: str) -> int:
    # 编码 = "<种类字母>:<C 符号名>"。符号进模块级 extern var 池，
    # asm 按 kind 选宽度装载（C++ gen_load_extern 同口径）。
    p: int = enc.find(":")
    if p <= 0 or p + 1 >= len(enc):
        unsup("cimport extern var encoding " + enc)
    kind: str = enc[0:p]
    sym: str = enc[p + 1:]
    if sym == "":
        unsup("cimport extern var symbol")
    gi: int = -1
    i: int = 0
    while i < len(CABI_VAR_POOL):
        if CABI_VAR_POOL[i] == sym + "|" + kind:
            gi = i
            break
        i += 1
    if gi < 0:
        CABI_VAR_POOL.append(sym + "|" + kind)
        gi = len(CABI_VAR_POOL) - 1
    if kind[0:1] == "A":
        # R89 records：T[N] 外部数组变量 = 符号地址（数组名退化），元素类型
        # 交给 ptr[T] 下标路径；asm 的 load.extern 对 A 码发 leaq 而非装载。
        ety: str = cabi_elem_view_ir(cabi_array_elem_kind(kind))
        if ety == "":
            unsup("cimport extern array " + enc)
        return fn_def(m, f, "ptr[" + ety + "]", "load.extern v" + str(gi))
    ty: str = cabi_type(kind)
    return fn_def(m, f, ty, "load.extern v" + str(gi))


def cabi_store_extern(m: IrMod, f: IrFn, enc: str, v: int) -> None:
    # C 全局变量写回（C++ gen_store_extern 同口径）。
    p: int = enc.find(":")
    if p <= 0 or p + 1 >= len(enc):
        unsup("cimport extern var encoding " + enc)
    kind: str = enc[0:p]
    sym: str = enc[p + 1:]
    gi: int = -1
    i: int = 0
    while i < len(CABI_VAR_POOL):
        if CABI_VAR_POOL[i] == sym + "|" + kind:
            gi = i
            break
        i += 1
    if gi < 0:
        CABI_VAR_POOL.append(sym + "|" + kind)
        gi = len(CABI_VAR_POOL) - 1
    if kind[0:1] == "A":
        unsup("assignment to C array variable " + sym)
    fn_emit(m, f, "store.extern", "store.extern v" + str(gi) + ", " + vs(v))


def cabi_kind(n: Node) -> str:
    if n.head == "Name(bool)":
        return "B"
    if n.head == "Name(int)":
        return "i"
    if n.head == "Name(int32)":
        return "d"
    if n.head == "Name(uint32)":
        return "u"
    if n.head == "Name(float32)":
        return "F"
    if n.head == "Name(char)" or n.head == "Name(int8)":
        return "x"
    if n.head == "Name(i8)":
        return "x"
    if n.head == "Name(uchar)" or n.head == "Name(uint8)":
        return "X"
    if n.head == "Name(u8)":
        return "X"
    if n.head == "Name(short)" or n.head == "Name(int16)":
        return "h"
    if n.head == "Name(i16)":
        return "h"
    if n.head == "Name(ushort)" or n.head == "Name(uint16)":
        return "H"
    if n.head == "Name(u16)":
        return "H"
    if n.head == "Name(uint64)" or n.head == "Name(ulong)":
        return "W"
    if n.head == "Name(u64)":
        return "W"
    if n.head == "Name(int64)" or n.head == "Name(long)":
        return "i"
    if n.head == "Name(float)":
        return "f"
    if n.head == "Name(str)":
        return "s"
    if n.head == "Constant(None)":
        return "v"
    if n.head == "Name(ptr)":
        return "b"
    if n.head[0:5] == "Name(" and head_args(n.head) in CABI_STRUCTS:
        # 带字段的 C struct：已布局的按值种类记 "@"（cabi_function 展开成
        # A<size>.<mask>; 的 SysV 分类码）；复杂布局未登记 -> 调用点拒编。
        if struct_find(head_args(n.head)) >= 0:
            return "@"
        return "?"
    # Optional[str]：C 侧可空 char*（NULL 原样传；返回时 NULL -> None）。
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].head == "Name(Callable)":
            return cabi_cb_kind(n)
        if n.kids[0].head == "Name(Optional)" and n.kids[1].head == "Name(str)":
            return "S"
        if n.kids[0].head == "Name(ptr)":
            # ptr[T]：C 侧就是地址（PyAdamas 侧是 Optional[int]）；接 list/bytes
            # 缓冲区时按调用点实参类型改用 buffer 编组（C++ method_cimport 同口径）。
            return "b"
        # 未建模的注解（Callable/回调/结构体按值等）：记成 "?"，
        # **不在声明期报错**（C++ load_cpya 也是全量解析，只在调用点校验）。
        # 调用到该函数时按 "?" 拒编（fail-closed，不静默按错 ABI 编组）。
        return "?"
    return "?"


def cabi_cb_scalar_ok(k: str) -> int:
    # C++ cimport.cpp callback_kind_ok：回调参数/返回只允许标量与指针。
    if k == "i" or k == "d" or k == "u" or k == "x" or k == "X":
        return 1
    if k == "h" or k == "H" or k == "W" or k == "f" or k == "B" or k == "b":
        return 1
    return 0


def cabi_cb_kind(n: Node) -> str:
    # .cpya 的 Callable[[P...], R] 回调参数：编码成
    #   "C" + 两位参数个数 + 返回码 + 参数码...
    # 跳板按这份签名把 C 侧两套寄存器搬进 PyAdamas 统一约定。
    if len(n.kids) != 2:
        unsup("cimport Callable shape")
    arg: Node = n.kids[1]
    if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
        unsup("cimport Callable needs the form Callable[[param, ...], ret]")
    plist: Node = arg.kids[0]
    if plist.kind != "SEQ" or plist.head != "List":
        unsup("cimport Callable parameter list must be a list")
    params: list[str] = []
    ni: int = 0
    nf: int = 0
    i: int = 0
    while i < len(plist.kids):
        k: str = cabi_kind(plist.kids[i])
        if cabi_cb_scalar_ok(k) == 0 or k == "v":
            unsup("cimport callback parameter type not supported")
        if k == "f":
            nf += 1
        else:
            ni += 1
        params.append(k)
        i += 1
    ret: str = cabi_kind(arg.kids[1])
    if ret != "v" and cabi_cb_scalar_ok(ret) == 0:
        unsup("cimport callback return type not supported")
    if ni > 6 or nf > 8:
        unsup("cimport callback has too many parameters (no stack-passed callback args)")
    if len(params) > 99:
        unsup("cimport callback has too many parameters")
    ntxt: str = str(len(params))
    if len(params) < 10:
        ntxt = "0" + ntxt
    out: str = "C" + ntxt + ret
    i = 0
    while i < len(params):
        out += params[i]
        i += 1
    return out


def cabi_sig_chunks(sig: str) -> list[str]:
    # 外层 ABI 串按实参切分：普通实参是一字符，回调实参是自描述的
    # "C<两位个数><返回码><参数码...>"（长度 = 4 + 参数个数）。
    body: str = sig[1:]
    if len(body) > 0 and body[len(body) - 1] == "V":
        body = body[0:len(body) - 1]
    out: list[str] = []
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "C":
            if i + 4 > len(body):
                unsup("cimport callback signature")
            d1: int = ord(body[i + 1]) - 48
            d2: int = ord(body[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                unsup("cimport callback signature")
            n: int = d1 * 10 + d2
            if n > 99 or i + 4 + n > len(body):
                unsup("cimport callback signature")
            out.append(body[i:i + 4 + n])
            i += 4 + n
        else:
            out.append(c)
            i += 1
    return out


def cabi_cb_arg_ty(k: str) -> str:
    # stage0 typecheck call_forms.cpp 的 cb_arg_ty：Int32/UInt32/Ptr 都按
    # 默认 int 检查；只有显式定宽类型与 float/bool 保留类型文本。
    if k == "f":
        return IR_FLOAT
    if k == "B":
        return IR_BOOL
    if k == "x":
        return "i8"
    if k == "X":
        return "u8"
    if k == "h":
        return "i16"
    if k == "H":
        return "u16"
    if k == "W":
        return "u64"
    return IR_INT


def cabi_cb_assignable(want: str, got: str) -> int:
    # 与 stage0 assignable 的回调检查面同口径：unknown/空放行；int 家族按
    # 无信息损失加宽；Optional[T] 当 T 用（ptr[T] 的 "int | None"）。
    if got == "unknown" or got == "":
        return 1
    if want == got:
        return 1
    if want == IR_FLOAT and (got == IR_INT or got == IR_BOOL):
        return 1
    if want == IR_INT:
        if got == IR_BOOL or got == "i8" or got == "i16" or got == "i32":
            return 1
        if got == "u8" or got == "u16":
            return 1
        # C Ptr 形参在 stage0 回调检查里就是 t_int()；ptr[T] 注解（scalar
        # 车道的类型文本）与 Optional 指针（int | None）都按地址兼容。
        if got == "ptr" or got[0:4] == "ptr[":
            return 1
    if want == "i32" and (got == "i8" or got == "i16"):
        return 1
    if want == "i16" and got == "i8":
        return 1
    if want == "u64" and (got == "u8" or got == "u16" or got == "u32"):
        return 1
    if want == "u32" and (got == "u8" or got == "u16"):
        return 1
    if want == "u16" and got == "u8":
        return 1
    if len(got) > 7 and got[len(got) - 7:] == " | None":
        return cabi_cb_assignable(want, got[0:len(got) - 7])
    return 0


def cabi_cb_check(ch: str, got: str, key: str, argn: int) -> None:
    # 实参必须是函数值，且形参/返回类型与 .cpya 的回调声明兼容
    # （C++ typecheck/call_forms.cpp check_cb 同口径）。
    if got[0:5] != "func(":
        unsup("cimport " + key + " argument " + str(argn) +
              ": callback expects a function, got " + got)
    parts: list[str] = ty_func_parts(got)
    n: int = (ord(ch[1]) - 48) * 10 + (ord(ch[2]) - 48)
    if len(parts) != n + 1:
        unsup("cimport " + key + " argument " + str(argn) +
              ": callback expects " + str(n) + " parameter(s)")
    j: int = 0
    while j < n:
        want: str = cabi_cb_arg_ty(ch[4 + j])
        if cabi_cb_assignable(want, parts[j]) == 0:
            unsup("cimport " + key + " argument " + str(argn) +
                  " callback parameter " + str(j + 1) + ": expected " + want +
                  ", got " + parts[j])
        j += 1
    if ch[3] != "v":
        want2: str = cabi_cb_arg_ty(ch[3])
        if cabi_cb_assignable(want2, parts[n]) == 0:
            unsup("cimport " + key + " argument " + str(argn) +
                  " callback returns " + parts[n] + ", expected " + want2)


def cabi_const_emit(m: IrMod, f: IrFn, enc: str) -> int:
    # 常量编码 = "<类型字母>:<族标记><值>"（见 cabi_decls 的常量分支）。
    p: int = enc.find(":")
    if p < 0:
        unsup("cimport constant encoding " + enc)
    ty: str = enc[0:p]
    val: str = enc[p + 1:]
    if ty == "f":
        return e_const_float(m, f, float(val[1:]))
    if ty == "s":
        return e_const_str(m, f, intern_str(m, val[1:]))
    if ty == "B":
        return e_const_bool(m, f, 1 if val == "b1" else 0)
    if val[0:1] == "i":
        digits: str = val[1:]
        if digits[0:1] == "-":
            return e_const_int(m, f, int(digits))
        if len(digits) > 3 and digits[len(digits) - 3:] == "u64":
            # 大无符号字面量：parser 的 "...u64" 后缀 -> u64 常量。
            return e_const_int_ty(m, f, parse_u64_text(digits[0:len(digits) - 3]), "u64")
        if ty == "W":
            return e_const_int_ty(m, f, parse_u64_text(digits), "u64")
        if ty == "x" or ty == "X" or ty == "h" or ty == "H":
            return e_const_int_ty(m, f, int(digits), cabi_type(ty))
        return e_const_int(m, f, parse_u64_text(digits))
    unsup("cimport constant encoding " + enc)
    return 0


def cabi_is_alias(nm: str) -> int:
    # cimport 的别名（cimport clib as c 里的 c）是模块名，不是值。
    i: int = 0
    while i < len(CABI_ALIASES):
        if CABI_ALIASES[i] == nm:
            return 1
        i += 1
    return 0


def cabi_member_ty(row: int) -> str:
    # cimport 成员的类型：常量按声明类型（# 编码的族标记），
    # extern var 按声明类型（#V 编码），函数无值类型。
    sig: str = CABI_SIGS[row]
    if sig == "#" or sig == "#V":
        enc: str = CABI_VALUES[row]
        p: int = enc.find(":")
        if p <= 0:
            return IR_INT
        k: str = enc[0:p]
        if k[0:1] == "A":
            ety2: str = cabi_elem_view_ir(cabi_array_elem_kind(k))
            if ety2 != "":
                return "ptr[" + ety2 + "]"
            return IR_INT
        if k == "f" or k == "F":
            return IR_FLOAT
        if k == "W" or k == "x" or k == "X" or k == "h" or k == "H":
            return cabi_type(k)
        if k == "B":
            return IR_BOOL
        if k == "s":
            return IR_STR
        return IR_INT
    return IR_INT
