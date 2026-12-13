# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native2.py —— R61 T-COV B04 新增段（native 模块成员余项专路径：
#   operator.index/length_hint 特化降级、os.makedirs 手工实参装配、native 表成员的
#   统一实参绑定（关键字实参名 + 缺省值 + coerce，复刻 stage0 Lowerer::bind_args 两遍序））。
# 顺序契约：lower_native.py → lower_native2.py → lower_pymod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R61 T-COV B04：native 成员表余项（operator/os 专路径 + 通用实参绑定）──────
# stage0 对照：lower/module/import_stdlib.cpp（operator.index/length_hint/setitem/
# delitem 的调用点特化）、lower/module/import_native.cpp 的 call_native +
# os.makedirs 手工装配 + lower/call.cpp 的 Lowerer::bind_args。
#
# 口径要点（stage0 实测 -O0）：
#   * bind_args 两遍序：先按书写序求值全部给定实参（位置序，然后关键字书写序），
#     再按形参序补缺省常量，最后按形参序 coerce；IR 实参永远按形参序。
#   * operator.index(x)：整数域原样返回 x（不发指令）；其余类型发射
#     const.str(TypeError) + const.str(msg) + raise（保护区里用 pa_eh_raise），
#     随后按 stage0 的 noreturn 口径分配一个幽灵 const.int 0（块已终止，不发射）。
#   * operator.length_hint(x[, default])：先把 default（缺省 const.int 0）求值，
#     有 len 的容器发 len 指令，否则直接返回 default。
#   * os.makedirs(name[, exist_ok])：pa_os_makedirs 的 void 调用形态
#     （C++ call_void），默认 exist_ok=False 的 const 在位置实参之后、关键字之前发射。

# 表成员的关键字形参名（来自 stdlib/sigs/*.pysig 的声明；stage0 FuncInfo 同源）。
# 行格式：mod.member|name1,name2,...。表里没有的成员不接受关键字实参（与原行为一致）。
MOD_PARAM_N: list[str] = [
    "math.isclose|a,b,rel_tol,abs_tol",
]


def mod_param_names(mod: str, member: str) -> list[str]:
    key: str = mod + "." + member
    i: int = 0
    while i < len(MOD_PARAM_N):
        row: str = MOD_PARAM_N[i]
        p: int = row.find("|")
        if p >= 0 and row[0:p] == key:
            return mod_csv(row[p + 1:len(row)])
        i += 1
    return []


def mod_def_ty(enc: str) -> str:
    # 缺省值编码首字符 -> 常量静态类型（mod_default_emit 的发射口径）。
    if enc == "":
        return ""
    c: str = enc[0:1]
    if c == "i":
        return IR_INT
    if c == "f":
        return IR_FLOAT
    if c == "b":
        return IR_BOOL
    if c == "s":
        return IR_STR
    if c == "y":
        return "bytes"
    if c == "n":
        return IR_NONE
    return ""


def mod_bind_args(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> list[int]:
    # stage0 Lowerer::bind_args 的 -O0 IR 口径（两遍序 + 缺省值 + 按形参序 coerce）。
    row: str = mod_fn_row(mod, member)
    ps: list[str] = mod_row_parts(row)
    params: list[str] = mod_csv(ps[3])
    defs: list[str] = mod_csv(ps[5])
    names: list[str] = mod_param_names(mod, member)
    args: list[Node] = maybe_grp(n, "args:")
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    if len(args) > len(params):
        unsup("import " + mod + " member " + member + " (实参过多)")
    # Pass A1：位置实参按书写序求值（coerce 延迟到全部实参求值之后）。
    i = 0
    while i < len(args):
        atys[i] = expr_type(m, env, args[i])
        vals[i] = gen_expr(m, f, env, args[i])
        hasv[i] = 1
        i += 1
    # Pass A2：关键字实参按书写序求值，按形参名落位。
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab[0:8] == "keyword ":
            kname: str = lab[8:len(lab) - 1]
            pi: int = -1
            k: int = 0
            while k < len(names):
                if names[k] == kname:
                    pi = k
                k += 1
            if pi < 0:
                unsup("import " + mod + " member " + member + " (未知关键字实参 " + kname + ")")
            if hasv[pi] == 1:
                unsup("import " + mod + " member " + member + " (重复实参 " + kname + ")")
            kn: Node = n.groups[j].kids[0]
            atys[pi] = expr_type(m, env, kn)
            vals[pi] = gen_expr(m, f, env, kn)
            hasv[pi] = 1
        j += 1
    # Pass B：缺省值按形参序发射（stage0 emit_default）。
    i = 0
    while i < len(params):
        if hasv[i] == 0:
            denc: str = ""
            if i < len(defs):
                denc = defs[i]
            if denc == "":
                unsup("import " + mod + " member " + member + " (实参不足)")
            want0: str = mod_ty_of(params[i])
            vals[i] = mod_default_emit(m, f, want0, denc)
            atys[i] = mod_def_ty(denc)
        i += 1
    # Pass C：按形参序 coerce（stage0 bind_args 的最终转换遍）。
    i = 0
    while i < len(params):
        want: str = mod_ty_of(params[i])
        if atys[i] != want and want != "unknown" and want != "":
            vals[i] = mod_coerce_raw(m, f, vals[i], atys[i], want)
        i += 1
    return vals


def mod_op_int_domain(t: str) -> int:
    # stage0 lower_operator 的 int_domain：int/bool/定宽整数/big/unknown。
    if t == "" or t == "unknown":
        return 1
    if t == IR_INT or t == IR_BOOL or t == "big":
        return 1
    if fixed_int_ty(t) == 1:
        return 1
    return 0


def mod_raise_type_msg(m: IrMod, f: IrFn, tn: str, msg: str) -> None:
    # stage0 raise_rt(Raise) 的静态两点：保护区里 pa_eh_raise，否则 pa_raise。
    tv: int = e_const_str(m, f, intern_str(m, tn))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    if f.zc_depth > 0:
        e_call_rt_void(m, f, "pa_eh_raise", [tv, mv])
        return
    e_call_rt_void(m, f, "pa_raise", [tv, mv])


def op_index_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # operator.index(x)：整数域原样返回；其余类型运行期 TypeError（CPython 消息）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("operator.index() expects 1 argument")
    aty: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    t: str = natcls_strip_opt(aty)
    if mod_op_int_domain(t) == 1:
        return v
    what: str = "object"
    if t == IR_FLOAT:
        what = "float"
    elif t == IR_STR:
        what = "str"
    elif t == "bytes":
        what = "bytes"
    elif ty_is_list_ty(t) == 1:
        what = "list"
    elif ty_is_dict_ty(t) == 1:
        what = "dict"
    elif ty_is_set_ty(t) == 1:
        what = "set"
    elif ty_is_tuple_ty(t) == 1:
        what = "tuple"
    mod_raise_type_msg(m, f, "TypeError",
                       "'" + what + "' object cannot be interpreted as an integer")
    # stage0 返回 const_int(0)：块已被 noreturn raise 终止，只分配幽灵 vreg。
    return e_const_int(m, f, 0)


def mod_has_len_ty(t: str) -> int:
    if t == IR_STR or t == "bytes":
        return 1
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return 1
    if ty_is_dict_ty(t) == 1 or ty_is_set_ty(t) == 1:
        return 1
    if ty_is_range_ty(t) == 1:
        return 1
    return 0


def op_length_hint_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # operator.length_hint(x[, default])：先求值 default（缺省 const.int 0），
    # 有 len 的容器发 len 指令，否则直接返回 default（stage0 不抛）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("operator.length_hint() expects 1 or 2 arguments")
    aty: str = expr_type(m, env, args[0])
    v: int = gen_expr(m, f, env, args[0])
    dv: int = -1
    if len(args) == 2:
        dv = gen_expr(m, f, env, args[1])
    else:
        dv = e_const_int(m, f, 0)
    if mod_has_len_ty(natcls_strip_opt(aty)) == 1:
        return e_len(m, f, v)
    return dv


def os_makedirs_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # os.makedirs(name[, exist_ok=False])：pa_os_makedirs 的 void 调用形态。
    # stage0 求值序：位置实参（先 coerce）→ 默认 exist_ok=False 的 const → 关键字。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("os.makedirs() takes 1 or 2 arguments")
    aty: str = expr_type(m, env, args[0])
    p: int = gen_expr(m, f, env, args[0])
    p = mod_coerce_raw(m, f, p, aty, IR_STR)
    ok: int = e_const_bool(m, f, 0)
    if len(args) == 2:
        aty1: str = expr_type(m, env, args[1])
        ok = gen_expr(m, f, env, args[1])
        ok = mod_coerce_raw(m, f, ok, aty1, IR_BOOL)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab[0:8] == "keyword ":
            kname: str = lab[8:len(lab) - 1]
            if kname != "exist_ok":
                unsup("os.makedirs() got an unexpected keyword argument '" + kname + "'")
            kn: Node = n.groups[j].kids[0]
            kty: str = expr_type(m, env, kn)
            ok = gen_expr(m, f, env, kn)
            ok = mod_coerce_raw(m, f, ok, kty, IR_BOOL)
        j += 1
    e_call_rt_void(m, f, "pa_os_makedirs", [p, ok])
    return e_const_none(m, f)


def op_setitem_call(m: IrMod, f: IrFn, env: Env, n: Node, is_set: int) -> int:
    # operator.setitem(obj, key, value) / delitem(obj, key)：stage0 静态类型能定的
    # 接收者发 TypeError（消息逐字对齐 CPython），其余走运行期 pa_any_setindex/
    # pa_any_delindex；接收者 unknown 且值是 float 时先装箱（同下标写入约定）。
    args: list[Node] = maybe_grp(n, "args:")
    want: int = 3
    if is_set == 0:
        want = 2
    if len(args) != want:
        if is_set == 1:
            unsup("operator.setitem() expects 3 arguments")
        unsup("operator.delitem() expects 2 arguments")
    oty: str = expr_type(m, env, args[0])
    o: int = gen_expr(m, f, env, args[0])
    k: int = gen_expr(m, f, env, args[1])
    v: int = -1
    if is_set == 1:
        v = gen_expr(m, f, env, args[2])
    t: str = natcls_strip_opt(oty)
    name: str = ""
    str_like: int = 0
    if ty_is_tuple_ty(t) == 1:
        name = "tuple"
        str_like = 1
    elif t == IR_STR or t == "bytes":
        name = "str"
        str_like = 1
    elif t == IR_INT or fixed_int_ty(t) == 1:
        name = "int"
    elif t == IR_FLOAT:
        name = "float"
    elif t == IR_BOOL:
        name = "bool"
    elif t == IR_NONE:
        name = "NoneType"
    if name != "":
        if is_set == 1:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object does not support item assignment")
        elif str_like == 1:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object doesn't support item deletion")
        else:
            mod_raise_type_msg(m, f, "TypeError",
                               "'" + name + "' object does not support item deletion")
        return e_const_none(m, f)
    if is_set == 1:
        if (t == "" or t == "unknown") and expr_type(m, env, args[2]) == IR_FLOAT:
            v = coerce(m, f, v, IR_FLOAT, "unknown")
        e_call_rt_void(m, f, "pa_any_setindex", [o, k, v])
    else:
        e_call_rt_void(m, f, "pa_any_delindex", [o, k])
    return e_const_none(m, f)


def pymod_fn_value(m: IrMod, f: IrFn, mod: str, member: str) -> int:
    # R61 T-COV B04：纯 Python 模块函数作值（`typing.overload is not None`、
    # 函数值传递）。stage0 口径 = extern 全局 load.global gN，全局类型是
    # func(...) 文本（模块 init 里由跨模块函数地址初始化；load 不做 RC）。
    fi: int = pymod_fn_row(mod, member)
    if fi < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    fty: str = pymod_ftype(PY_FN_PARAMS[fi], PY_FN_DEFS[fi], PY_FN_RET[fi])
    gi: int = pymod_extern_global(m, mod, member, fty)
    return e_load_global(m, f, gi, fty)


# ── R78：sys.exc_info（P4 块3 的 native 调用点）──────────────────────
# stage0 对照：src/lower/module/import.cpp 的 native_fn（sys.exc_info →
# RtFn::ExcInfo）+ src/typecheck/builtin_sigs.cpp 的 sys 签名（返回类型含
# ClassObj，.pysig 注解语法表达不了）。-O0 IR 实测：无实参/关键字，
#   %v = call.rt pa_exc_info() ; tuple[type[Exception], unknown, unknown]
#   _ = call.rt pa_rc_temp(%v)
# 即堆返回 +1 进临时栈，写槽按 retain（rc_temp_push_borrowed 口径）。
EXC_INFO_TY: str = "tuple[type[Exception], unknown, unknown]"


def exc_info_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if call_has_keywords(n) == 1 or len(maybe_grp(n, "args:")) != 0:
        unsup("sys.exc_info() takes no arguments")
    v: int = e_call_rt(m, f, "pa_exc_info", EXC_INFO_TY, [])
    rc_temp_push_borrowed(m, f, v)
    return v


def mod_special_ret_ty(m: IrMod, env: Env, n: Node, mod: str, member: str) -> str:
    # 非表成员的调用结果静态类型（expr_type 的 mod_resolve_attr==1 分支用）。
    # R78：sys.exc_info() 的返回类型含 ClassObj，只能在这里给出（stage0
    # typecheck/builtin_sigs.cpp 的 sys 分支同文本）。
    if mod == "sys" and member == "exc_info":
        return EXC_INFO_TY
    if mod == "operator":
        if member == "index" or member == "length_hint":
            return IR_INT
        if member == "setitem" or member == "delitem":
            return IR_NONE
    # R74 模块链：random 的 rng 首参成员（类型信息在 mod_call_special 发射）。
    if mod == "random" and (member == "getrandbits" or member == "randrange"):
        return IR_INT
    return ""


def mod_call_special(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    # 专路径分派：返回 -1 = 不命中（交回通用表路径）；否则返回结果 vreg。
    # R78：sys.exc_info()（P4 块3；stage0 import.cpp native_fn → RtFn::ExcInfo）。
    if mod == "sys" and member == "exc_info":
        return exc_info_call(m, f, env, n)
    if mod == "operator":
        if member == "index":
            return op_index_call(m, f, env, n)
        if member == "length_hint":
            return op_length_hint_call(m, f, env, n)
        if member == "setitem":
            return op_setitem_call(m, f, env, n, 1)
        if member == "delitem":
            return op_setitem_call(m, f, env, n, 0)
    if mod == "os" and member == "makedirs":
        return os_makedirs_call(m, f, env, n)
    if mod == "random" and member == "getrandbits":
        # R74 模块链：stage0 import_native.cpp 的 randrange/getrandbits 手工装配
        #（rt 签名带 rng 首参哨兵 0；stdlib/secrets.py 用它当随机源）。
        ar: list[Node] = maybe_grp(n, "args:")
        if len(ar) != 1:
            unsup("random.getrandbits() takes exactly one argument")
        atr: str = expr_type(m, env, ar[0])
        kv: int = gen_expr(m, f, env, ar[0])
        kv = coerce(m, f, kv, atr, IR_INT)
        return e_call_rt(m, f, "pa_random_getrandbits", IR_INT,
                         [e_const_int(m, f, 0), kv])
    if mod == "random" and member == "randrange":
        # 同 stage0：1/2/3 个实参 → RandRange(0, a, b, step)（rng 首参 0）。
        ar2: list[Node] = maybe_grp(n, "args:")
        if len(ar2) < 1 or len(ar2) > 3:
            unsup("random.randrange() takes 1 to 3 arguments")
        a0: int = e_const_int(m, f, 0)
        b0: int = e_const_int(m, f, 0)
        st0: int = e_const_int(m, f, 1)
        if len(ar2) == 1:
            b0 = coerce(m, f, gen_expr(m, f, env, ar2[0]),
                        expr_type(m, env, ar2[0]), IR_INT)
        else:
            a0 = coerce(m, f, gen_expr(m, f, env, ar2[0]),
                        expr_type(m, env, ar2[0]), IR_INT)
            b0 = coerce(m, f, gen_expr(m, f, env, ar2[1]),
                        expr_type(m, env, ar2[1]), IR_INT)
            if len(ar2) == 3:
                st0 = coerce(m, f, gen_expr(m, f, env, ar2[2]),
                             expr_type(m, env, ar2[2]), IR_INT)
        return e_call_rt(m, f, "pa_random_randrange", IR_INT,
                         [e_const_int(m, f, 0), a0, b0, st0])
    return -1
