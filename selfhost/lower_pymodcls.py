# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymodcls.py —— R48 新增段（纯 Python stdlib 模块类：布局/方法表/降级）。
# 顺序契约：lower_pymod.py → lower_pymodcls.py → lower_expr.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
PM_C_FBASE: list[int] = []    # 基类字段数（布局偏移用）
PM_C_FNAMES: list[list[str]] = []
PM_C_FTYS: list[list[str]] = []
PM_C_MS: list[int] = []       # 方法表起始下标
PM_C_MN: list[int] = []       # 方法数
# 方法表（扁平；每类连续一段）
PM_M_NAME: list[str] = []
PM_M_KIND: list[int] = []     # 0 normal 1 static 2 classmethod 3 @get 4 @set 5 @del 9 unsupported
PM_M_SLOT: list[int] = []
PM_M_PTYS: list[list[str]] = []
PM_M_PNAMES: list[list[str]] = []
PM_M_DEFS: list[list[str]] = []
PM_M_RET: list[str] = []      # "" = 未注解/未建模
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
        PM_C_FBASE.pop()
        PM_C_FNAMES.pop()
        PM_C_FTYS.pop()
        PM_C_MS.pop()
        PM_C_MN.pop()
    while len(PM_M_NAME) > 0:
        PM_M_NAME.pop()
        PM_M_KIND.pop()
        PM_M_SLOT.pop()
        PM_M_PTYS.pop()
        PM_M_PNAMES.pop()
        PM_M_DEFS.pop()
        PM_M_RET.pop()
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
        i: int = 0
        npos_seen: int = 0
        while i < len(fn.args_info) and kind != 9:
            a: ArgRec = fn.args_info[i]
            k: str = a.kind
            if k == "vararg" or k == "kwarg":
                kind = 9
                break
            pty: str = "unknown"
            if a.ann.kind != "":
                pty = pymod_ann_ty(a.ann, mod)
            if npos_seen < skip:
                npos_seen += 1
                i += 1
                continue
            if k == "kwonly":
                if started_kw == 0:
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
            PM_C_FBASE.append(0)
            PM_C_FNAMES.append([])
            PM_C_FTYS.append([])
            PM_C_MS.append(len(PM_M_NAME))
            PM_C_MN.append(0)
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


# ── 降级：实参绑定（stage0 bind_args 同口径）──────────────────────
def pymodcls_bind_args(m: IrMod, f: IrFn, env: Env, n: Node,
                       params: list[str], defs: list[str], pnames: list[str],
                       diag: str) -> list[int]:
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
        if pty != "unknown" and aty != pty:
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
        if pty2 != "unknown" and aty2 != pty2:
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


def pymodcls_rc_ret(m: IrMod, f: IrFn, v: int, ret: str) -> None:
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
    if PM_C_EXC[ci] == 1:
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
        unsup("module class " + PM_C_NAME[ci] + "." + attr +
              " static/class method call not modeled")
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
    pymodcls_rc_ret(m, f, res, ret)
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
    pymodcls_rc_ret(m, f, res, ret)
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
    store_field(m, f, fty, base, off, v2)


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
    unsup("module class " + PM_C_NAME[ci] + " has no attribute " + attr)
    return ""


def pymodcls_dunder_str(m: IrMod, f: IrFn, env: Env, arg: Node, ty: str,
                        dunder: str) -> int:
    # stage0 convert_to(Class→Str)：vcall __str__/__repr__（槽来自模块方法表），
    # 返回新堆串 → rc_temp（fresh 口径，写槽 take）。
    ci: int = pymodcls_by_ty(ty)
    row: int = pymodcls_method_row(ci, dunder)
    if row < 0:
        unsup("module class " + ty + " has no " + dunder)
    if PM_M_KIND[row] != 0:
        unsup("module class " + ty + "." + dunder + " kind not modeled")
    if PM_M_RET[row] != IR_STR:
        unsup("module class " + ty + "." + dunder + " return type not str")
    recv: int = gen_expr(m, f, env, arg)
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
    ci: int = pymodcls_exc_lookup(mod, member)
    if ci < 0:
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
    k1: str = pymodcls_ref_key(args[0])
    k2: str = pymodcls_ref_key(args[1])
    if k1 == "" or k2 == "":
        unsup("issubclass 参数未建模（非模块类）")
    return e_const_bool(m, f, pymodcls_issubclass(k1, k2))
