# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_natcls.py —— R57 T-COV B04：原生模块类（datetime/pathlib/re/collections.deque）
# 的构造/方法/属性/模块函数数据表与降级（stage0 lower/module + lower/method 的 rt 直调口径）。
# 顺序契约：lower_pymodcls.py → lower_natcls.py → lower_expr.py（各 harness 用显式文件列表按序 cat，
# 禁止 glob 排序）；本段只用 lower_ir/lower_base/lower_native 的发射原语与 mod_* 表，被
# lower_expr/lower_expr2/lower_op/lower_call/lower_print/lower_base(调用期)/asm_analysis 调用。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R57 T-COV：原生模块类（B04 余项：datetime/pathlib/re/collections.deque）──────────
# 背景：R45 网关（lower_native.py）只建模 native 模块的**标量函数/常量**；R48 模块类机器
# （lower_pymodcls.py）建模的是**纯 Python 源模块**的类（vcall 槽）。原生类在 stage0 走
# 另一条口径（src/lower/module/import*.cpp + src/lower/method/method_native.cpp +
# method_misc.cpp 的 lower_method_regex/lower_method_match）：构造/方法都是**直调 rt 符号**
# （call.rt pa_date_new / pa_datetime_field / pa_path_* / pa_re_*），静态类型文本 =
# stage0 type_name（datetime / timedelta / pathlib.Path / re.Pattern / re.Match /
# collections.deque）。本段把这些表搬成运行期数据表（零逐模块特判），IR 形态全部按
# stage0 -O0 实测逐字节口径发射：
#   * 构造 = 实参按签名 coerce（int→int 无指令）+ 缺省 const 补全 + call.rt + push_temp；
#   * 方法 = 接收者先求值，再实参（+ 常量尾参如 weekday 的 field 序号 / re 的 mode），
#     返回堆值 push_temp（stage0 的临时栈口径，不是 fresh）；
#   * 属性 = 专用 rt getter（pa_datetime_field(recv, idx) / pa_path_name(recv) / ...），
#     堆返回 push_temp；
#   * 模块级函数（re.compile/search/sub.../datetime.now）= 实参 + 缺省 const + 常量尾参。
# 所有形态不匹配一律 fail-closed 并归因「原生模块类未建模」：不猜类型、不静默错值。

# 类表行：mod|Cls|IR 类型文本（stage0 type_name）
#   date/datetime 共用 TyKind::DateTime -> 文本都是 datetime；timedelta 独立。
NAT_CLS: list[str] = [
    "datetime|date|datetime",
    "datetime|datetime|datetime",
    "datetime|timedelta|timedelta",
    "pathlib|Path|pathlib.Path",
    "re|Pattern|re.Pattern",
    "re|Match|re.Match",
    "collections|deque|collections.deque",
]

# 构造表行：mod|Cls|rt 符号|kind|形参类型(逗号)|缺省(const 编码，空=必填)|从-import 全局类型文本
#   kind 0 = 普通定参（实参先求值/coerce，缺省补 const.int 0）；
#   kind 1 = datetime.timedelta 的单位换算装配（7 个 const 0 先发，再实参/关键字，
#            最后 days/micros/secs 的 mul+add，call 只吃 3 个归一化 int）；
#   kind 2 = collections.deque（maxlen const 0 先发；kwargs maxlen；实参 [iterable[, maxlen]]；
#            iterable 给定走 pa_deque_from_list，否则 pa_deque_new）。
NAT_CTOR: list[str] = [
    "datetime|date|pa_date_new|0|int,int,int||func(int, int, int) -> datetime",
    "datetime|datetime|pa_datetime_new|3|int,int,int,int,int,int|,,,i0,i0,i0|func(int, int, int, int=?, int=?, int=?) -> datetime",
    "datetime|timedelta|pa_timedelta_new|1|||func(int=?, int=?, int=?, int=?, int=?, int=?, int=?) -> timedelta",
    "pathlib|Path|pa_path_new|0|str||func(str) -> pathlib.Path",
    "collections|deque||2|||func() -> collections.deque",
]

# 方法表行：mod|Cls|方法名|rt 符号|形参类型(逗号；i=int s=str o=原样 b=bytes；后缀 ?=可选 int 缺省 0)|返回类型|push_temp|常量尾参
#   特殊形态（kwargs / 变长 / 归一化）由 natcls_meth_gen 内的专门分支处理，不进本表。
NAT_METH: list[str] = [
    "datetime|date|isoformat|pa_datetime_isoformat||str|1|",
    "datetime|date|strftime|pa_datetime_strftime|s|str|1|",
    "datetime|date|weekday|pa_datetime_field||int|0|#6",
    "datetime|date|isoweekday|pa_datetime_field||int|0|#7",
    "datetime|timedelta|total_seconds|pa_timedelta_total_seconds||float|0|",
    "pathlib|Path|exists|pa_path_exists||bool|0|",
    "pathlib|Path|is_file|pa_path_is_file||bool|0|",
    "pathlib|Path|is_dir|pa_path_is_dir||bool|0|",
    "pathlib|Path|is_absolute|pa_path_is_absolute||bool|0|",
    "pathlib|Path|read_bytes|pa_path_read_bytes||bytes|1|",
    "pathlib|Path|write_bytes|pa_path_write_bytes|b|int|0|",
    "pathlib|Path|iterdir|pa_path_iterdir||list[pathlib.Path]|1|",
    "pathlib|Path|glob|pa_path_glob|s|list[pathlib.Path]|1|",
    "pathlib|Path|rglob|pa_path_rglob|s|list[pathlib.Path]|1|",
    "pathlib|Path|resolve|pa_path_resolve||pathlib.Path|1|",
    "pathlib|Path|absolute|pa_path_absolute||pathlib.Path|1|",
    "pathlib|Path|touch|pa_path_touch||int|0|",
    "pathlib|Path|with_suffix|pa_path_with_suffix|s|pathlib.Path|1|",
    "pathlib|Path|with_name|pa_path_with_name|s|pathlib.Path|1|",
    "pathlib|Path|relative_to|pa_path_relative_to|p|pathlib.Path|1|",
    "re|Pattern|findall|pa_re_findall|s|list[str]|1|",
    "re|Pattern|finditer|pa_re_finditer|s|list[re.Match]|1|",
    "re|Match|groups|pa_re_groups||list[str]|1|",
    "re|Match|groupdict|pa_re_groupdict||dict[str, str]|1|",
    "re|Match|start|pa_re_start|i?|int|0|",
    "re|Match|end|pa_re_end|i?|int|0|",
    "re|Match|span|pa_re_span|i?|tuple[int, int]|1|",
    "re|Match|expand|pa_re_expand|s|str|1|",
]

# 属性表行：mod|Cls|属性|rt 符号|返回类型|push_temp|常量尾参
NAT_ATTR: list[str] = [
    "datetime|date|year|pa_datetime_field|int|0|#0",
    "datetime|date|month|pa_datetime_field|int|0|#1",
    "datetime|date|day|pa_datetime_field|int|0|#2",
    "datetime|date|hour|pa_datetime_field|int|0|#3",
    "datetime|date|minute|pa_datetime_field|int|0|#4",
    "datetime|date|second|pa_datetime_field|int|0|#5",
    "datetime|timedelta|days|pa_timedelta_field|int|0|#0",
    "datetime|timedelta|seconds|pa_timedelta_field|int|0|#1",
    "datetime|timedelta|microseconds|pa_timedelta_field|int|0|#2",
    "pathlib|Path|name|pa_path_name|str|1|",
    "pathlib|Path|stem|pa_path_stem|str|1|",
    "pathlib|Path|suffix|pa_path_suffix|str|1|",
    "pathlib|Path|parent|pa_path_parent|pathlib.Path|1|",
    "pathlib|Path|parts|pa_path_parts|tuple[str, ...]|1|",
    "re|Pattern|pattern|pa_re_pattern_str|str|1|",
    "re|Pattern|flags|pa_re_pattern_flags|int|0|",
    "re|Pattern|groups|pa_re_pattern_groups|int|0|",
    "re|Match|lastindex|pa_re_lastindex|int|0|",
    "re|Match|lastgroup|pa_re_lastgroup|str|1|",
    # R60 T-COV B04：deque.maxlen（stage0 method_native.cpp 的 DequeMaxlen）。
    "collections|deque|maxlen|pa_deque_maxlen|int|0|",
]

# 模块级函数行：mod|成员|rt 符号|形参类型(逗号；见上；支持 i0=可选 int 缺省 0)|返回类型|常量尾参
NAT_MODFN: list[str] = [
    "datetime|now|pa_datetime_now||datetime|#0",
    "datetime|today|pa_datetime_now||datetime|#1",
    "re|compile|pa_re_compile|s,i0|re.Pattern|",
    "re|search|pa_re_search_str|s,s,i0|opt_match|#0",
    "re|match|pa_re_search_str|s,s,i0|opt_match|#1",
    "re|fullmatch|pa_re_search_str|s,s,i0|opt_match|#2",
    "re|findall|pa_re_findall_str|s,s,i0|list[str]|",
    "re|finditer|pa_re_finditer_str|s,s,i0|list[re.Match]|",
    "re|sub|pa_re_sub_str|s,s,s,i0,i0|str|",
    "re|subn|pa_re_subn_str|s,s,s,i0,i0|tuple[str, int]|",
    "re|split|pa_re_split_str|s,s,i0,i0|list[str]|",
    "re|escape|pa_re_escape|s|str|",
    "re|purge|pa_re_purge||None|",
]

# 原生类 IR 类型文本（is_heap / sup_ty / 注解/窄化剥离用）。
# re.Match | None 是 stage0 的 Optional 文本（方法分派按内层类）。
NAT_IR_TYS: list[str] = [
    "datetime", "timedelta", "pathlib.Path", "re.Pattern", "re.Match",
    "collections.deque", "re.Match | None",
]

# from-import 原生类的绑定状态（from pathlib import Path 之后的 Path(...) 构造）。
NAT_IMP_N: list[str] = []
NAT_IMP_M: list[str] = []
NAT_IMP_C: list[str] = []
NAT_IMP_FN_N: list[str] = []
NAT_IMP_FN_M: list[str] = []
NAT_IMP_FN_F: list[str] = []


def natcls_reset() -> None:
    # R60 T-COV B04：collections/itertools from-import 绑定表同生命周期。
    it_reset()
    while len(COLL_IMP_N) > 0:
        COLL_IMP_N.pop()
        COLL_IMP_M.pop()
    while len(NAT_IMP_N) > 0:
        NAT_IMP_N.pop()
        NAT_IMP_M.pop()
        NAT_IMP_C.pop()
    while len(NAT_IMP_FN_N) > 0:
        NAT_IMP_FN_N.pop()
        NAT_IMP_FN_M.pop()
        NAT_IMP_FN_F.pop()


def natcls_row_parts(row: str) -> list[str]:
    return mod_row_parts(row)


def natcls_cls_row(mod: str, cls: str) -> str:
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[0] == mod and p[1] == cls:
            return NAT_CLS[i]
        i += 1
    return ""


def natcls_ctor_row(mod: str, cls: str) -> str:
    i: int = 0
    while i < len(NAT_CTOR):
        p: list[str] = natcls_row_parts(NAT_CTOR[i])
        if p[0] == mod and p[1] == cls:
            return NAT_CTOR[i]
        i += 1
    return ""


def natcls_meth_row(ci: int, name: str) -> str:
    # 先按类名精确查；date/datetime 共用 IR 类型 datetime —— 方法表按 date 行
    # 统一登记（两边运行期入口/签名相同），这里对 datetime 类回退到 date 行。
    p: list[str] = natcls_row_parts(NAT_CLS[ci])
    mod: str = p[0]
    cls: str = p[1]
    i: int = 0
    while i < len(NAT_METH):
        r: list[str] = natcls_row_parts(NAT_METH[i])
        if r[0] == mod and r[1] == cls and r[2] == name:
            return NAT_METH[i]
        i += 1
    if mod == "datetime" and cls == "datetime" or mod == "datetime" and cls == "date":
        i = 0
        while i < len(NAT_METH):
            r2: list[str] = natcls_row_parts(NAT_METH[i])
            if r2[0] == mod and r2[2] == name:
                return NAT_METH[i]
            i += 1
    return ""


def natcls_attr_row(ci: int, attr: str) -> str:
    p: list[str] = natcls_row_parts(NAT_CLS[ci])
    mod: str = p[0]
    cls: str = p[1]
    i: int = 0
    while i < len(NAT_ATTR):
        r: list[str] = natcls_row_parts(NAT_ATTR[i])
        if r[0] == mod and r[1] == cls and r[2] == attr:
            return NAT_ATTR[i]
        i += 1
    if mod == "datetime" and (cls == "datetime" or cls == "date"):
        i = 0
        while i < len(NAT_ATTR):
            r2: list[str] = natcls_row_parts(NAT_ATTR[i])
            if r2[0] == mod and r2[2] == attr:
                return NAT_ATTR[i]
            i += 1
    return ""


def natcls_modfn_row(mod: str, member: str) -> str:
    i: int = 0
    while i < len(NAT_MODFN):
        p: list[str] = natcls_row_parts(NAT_MODFN[i])
        if p[0] == mod and p[1] == member:
            return NAT_MODFN[i]
        i += 1
    return ""


def natcls_by_ty(ty: str) -> int:
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[2] == ty:
            return i
        i += 1
    return -1


def natcls_strip_opt(ty: str) -> str:
    if len(ty) > 7 and ty[len(ty) - 7:] == " | None":
        return ty[0:len(ty) - 7]
    return ty


def natcls_is_ty(t: str) -> int:
    i: int = 0
    while i < len(NAT_IR_TYS):
        if NAT_IR_TYS[i] == t:
            return 1
        i += 1
    return 0


def natcls_is_heap_ty(t: str) -> int:
    # 原生类全是 RC 堆对象（stage0 ty_kind_traits.heap）：灌注到 is_heap。
    if natcls_is_ty(t) == 1:
        return 1
    return 0


def natcls_ir_ty(mod: str, cls: str) -> str:
    row: str = natcls_cls_row(mod, cls)
    if row == "":
        return ""
    return natcls_row_parts(row)[2]


def natcls_ty_class(ty: str) -> list[str]:
    # IR 类型文本 -> [mod, Cls]；空列表 = 不是原生类。
    base: str = natcls_strip_opt(ty)
    i: int = 0
    while i < len(NAT_CLS):
        p: list[str] = natcls_row_parts(NAT_CLS[i])
        if p[2] == base:
            return [p[0], p[1]]
        i += 1
    return []


# ── from-import 绑定登记 ──────────────────────────────────────────
def natcls_imp_cls_add(bind: str, mod: str, cls: str) -> None:
    i: int = 0
    while i < len(NAT_IMP_N):
        if NAT_IMP_N[i] == bind:
            NAT_IMP_M[i] = mod
            NAT_IMP_C[i] = cls
            return
        i += 1
    NAT_IMP_N.append(bind)
    NAT_IMP_M.append(mod)
    NAT_IMP_C.append(cls)


def natcls_imp_cls_find(bind: str) -> int:
    i: int = 0
    while i < len(NAT_IMP_N):
        if NAT_IMP_N[i] == bind:
            return i
        i += 1
    return -1


def natcls_imp_fn_add(bind: str, mod: str, member: str) -> None:
    i: int = 0
    while i < len(NAT_IMP_FN_N):
        if NAT_IMP_FN_N[i] == bind:
            NAT_IMP_FN_M[i] = mod
            NAT_IMP_FN_F[i] = member
            return
        i += 1
    NAT_IMP_FN_N.append(bind)
    NAT_IMP_FN_M.append(mod)
    NAT_IMP_FN_F.append(member)


def natcls_imp_fn_find(bind: str) -> int:
    i: int = 0
    while i < len(NAT_IMP_FN_N):
        if NAT_IMP_FN_N[i] == bind:
            return i
        i += 1
    return -1


def natcls_scan_from(mod: str, member: str, bind: str) -> int:
    # mod_scan_import_from 的扩展钩子：识别原生类构造器/原生模块函数并登记
    # 绑定名（全局类型文本 = stage0 hoist_globals 口径）。1 = 已识别。
    # R60 T-COV B04：collections 三个构造型成员（Counter/defaultdict/OrderedDict）。
    if coll_is_member(mod, member) == 1:
        mod_glob_add(bind, coll_glob_ty(member))
        coll_imp_add(bind, member)
        return 1
    row: str = natcls_ctor_row(mod, member)
    if row != "":
        p: list[str] = natcls_row_parts(row)
        mod_glob_add(bind, p[6])
        natcls_imp_cls_add(bind, mod, member)
        return 1
    frow: str = natcls_modfn_row(mod, member)
    if frow != "":
        fp: list[str] = natcls_row_parts(frow)
        mod_glob_add(bind, natcls_modfn_ty_text(fp))
        natcls_imp_fn_add(bind, mod, member)
        return 1
    return 0


def natcls_ty_text_of(kind: str) -> str:
    # 形参类型编码 -> IR 类型文本：方法/模块函数用单字母（i/s/o/b/p），构造表用
    # 全名（int/str/bytes/float）。
    k: str = kind
    if len(k) > 0 and (k[len(k) - 1] == "?" or k[len(k) - 1] == "0"):
        k = k[0:len(k) - 1]
    if k == "i" or k == "int":
        return IR_INT
    if k == "s" or k == "str":
        return IR_STR
    if k == "b" or k == "bytes":
        return "bytes"
    if k == "f" or k == "float":
        return IR_FLOAT
    if k == "p":
        return "pathlib.Path"
    if k == "o":
        return "unknown"
    return ""


def natcls_modfn_ty_text(p: list[str]) -> str:
    # from-import 原生函数的全局类型文本：func(...) -> ret（默认值形参标 =?）。
    kinds: list[str] = mod_csv(p[3])
    s: str = "func("
    i: int = 0
    while i < len(kinds):
        if i > 0:
            s += ", "
        s += natcls_ty_text_of(kinds[i])
        if len(kinds[i]) > 0 and (kinds[i][len(kinds[i]) - 1] == "?" or kinds[i][len(kinds[i]) - 1] == "0"):
            s += "=?"
        i += 1
    s += ") -> "
    s += natcls_ret_text(p[4])
    return s


def natcls_pos_of_kw(n: Node, name: str) -> int:
    # 关键字实参在 n.groups 里的下标（"keyword <name>:" 组）；-1 = 没有。
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl == "keyword " + name + ":":
            return ig
        ig += 1
    return -1


def natcls_kw_count(n: Node) -> int:
    c: int = 0
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            c += 1
        ig += 1
    return c


def natcls_push_ret(m: IrMod, f: IrFn, v: int, ret: str) -> None:
    # stage0 统一口径：新堆结果 push_temp（不是 fresh——写槽走 retain）。
    if is_heap(ret) == 1:
        rc_temp_push_borrowed(m, f, v)


def natcls_gen_arg(m: IrMod, f: IrFn, env: Env, an: Node, kind: str) -> int:
    # 单个实参：按形参类型编码求值 + coerce；未知域直通（kindspec o）。
    k: str = kind
    while len(k) > 0 and (k[len(k) - 1] == "?" or k[len(k) - 1] == "0"):
        k = k[0:len(k) - 1]
    aty: str = expr_type(m, env, an)
    av: int = gen_expr(m, f, env, an)
    if k == "o":
        return av
    if k == "p":
        return natcls_path_arg_v(m, f, av, aty)
    if k == "b":
        return coerce(m, f, av, aty, "bytes")
    return coerce(m, f, av, aty, natcls_ty_text_of(kind))


def natcls_path_arg_v(m: IrMod, f: IrFn, av: int, aty: str) -> int:
    # Path 类方法的 path-like 实参（stage0 method_native.cpp path_arg）：
    # str 原样；Path 取底层串（pa_path_str）；unknown 走运行期探针 pa_any_path_str。
    if aty == IR_STR:
        return av
    if aty == "pathlib.Path":
        s: int = e_call_rt(m, f, "pa_path_str", IR_STR, [av])
        rc_temp_push_borrowed(m, f, s)
        return s
    # R61 T-COV B04：其余静态类型（int 等）同样走运行期探针 —— stage0 path_arg
    # 的 else 分支就是 AnyPathStr（运行期抛可捕获的 TypeError，非编译期拒绝）；
    # 此前这里 fail-closed，pathlike_protocol 的 q.joinpath(123) 被误拒。
    s2: int = e_call_rt(m, f, "pa_any_path_str", IR_STR, [av])
    rc_temp_push_borrowed(m, f, s2)
    return s2


def natcls_gen_path_arg(m: IrMod, f: IrFn, env: Env, an: Node) -> int:
    av: int = gen_expr(m, f, env, an)
    return natcls_path_arg_v(m, f, av, expr_type(m, env, an))


def natcls_mul_add(m: IrMod, f: IrFn, a: int, k: int, b: int) -> int:
    # stage0 import_misc_time.cpp 的 mul_add：(a * k) + b。
    mv: int = e_bin_ty(m, f, "mul", IR_INT, a, e_const_int(m, f, k))
    return e_bin_ty(m, f, "add", IR_INT, mv, b)


def natcls_ctor_gen(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, cls: str) -> int:
    row: str = natcls_ctor_row(mod, cls)
    if row == "":
        unsup("原生模块类构造 " + mod + "." + cls + " 未建模")
        return -1
    p: list[str] = natcls_row_parts(row)
    sym: str = p[2]
    kind: int = int(p[3])
    ret: str = natcls_ir_ty(mod, cls)
    args: list[Node] = maybe_grp(n, "args:")
    if kind == 2:
        return natcls_ctor_deque(m, f, env, n, sym, ret)
    if kind == 1:
        return natcls_ctor_timedelta(m, f, env, n, sym, ret)
    if kind == 3:
        return natcls_ctor_datetime(m, f, env, n, sym, ret)
    if natcls_kw_count(n) != 0:
        unsup(mod + "." + cls + "() 不收关键字实参")
    ptys: list[str] = mod_csv(p[4])
    defs: list[str] = mod_csv(p[5])
    if len(args) > len(ptys):
        unsup(mod + "." + cls + "() 实参过多")
    argv: list[int] = []
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], ptys[i]))
        i += 1
    while i < len(ptys):
        denc: str = ""
        if i < len(defs):
            denc = defs[i]
        if denc == "" or denc[0:1] != "i":
            unsup(mod + "." + cls + "() 实参不足")
        argv.append(e_const_int(m, f, int(denc[1:len(denc)])))
        i += 1
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_ctor_datetime(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # stage0 import_misc_time.cpp：先 y/mo/d，再 h/mi/s 三个 const 0 缺省，
    # 6 参时再求值 3 个时间实参（const 缺省留在 IR 里是死指令，逐字节要保留）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 3 and len(args) != 6:
        unsup("datetime.datetime() 需要 3 或 6 个实参")
    if natcls_kw_count(n) != 0:
        unsup("datetime.datetime() 不收关键字实参")
    argv: list[int] = []
    i: int = 0
    while i < 3:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        argv.append(coerce(m, f, av, aty, IR_INT))
        i += 1
    argv.append(e_const_int(m, f, 0))
    argv.append(e_const_int(m, f, 0))
    argv.append(e_const_int(m, f, 0))
    # 6 参：h/mi/s 三个变量被实参覆盖（IR 里 const 缺省是死指令，保留）。
    if len(args) == 6:
        while i < 6:
            aty2: str = expr_type(m, env, args[i])
            av2: int = gen_expr(m, f, env, args[i])
            argv[i] = coerce(m, f, av2, aty2, IR_INT)
            i += 1
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_ctor_timedelta(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # stage0：7 个单位 const 0 先发（days,seconds,micros,ms,minutes,hours,weeks），
    # 再位置实参/同名关键字覆盖，最后归一化 days/micros/secs 三个运行期实参。
    vals: list[int] = []
    i: int = 0
    while i < 7:
        vals.append(e_const_int(m, f, 0))
        i += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 7:
        unsup("datetime.timedelta() 实参过多")
    i = 0
    while i < len(args):
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        vals[i] = coerce(m, f, av, aty, IR_INT)
        i += 1
    names: list[str] = ["days", "seconds", "microseconds", "milliseconds",
                       "minutes", "hours", "weeks"]
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            kx: int = -1
            j: int = 0
            while j < len(names):
                if names[j] == kn:
                    kx = j
                j += 1
            if kx < 0:
                unsup("datetime.timedelta() 关键字 " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("datetime.timedelta() 关键字形态")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            vals[kx] = coerce(m, f, kav, kat, IR_INT)
        ig += 1
    days: int = natcls_mul_add(m, f, vals[6], 7, vals[0])
    micros: int = natcls_mul_add(m, f, vals[3], 1000, vals[2])
    secs_inner: int = natcls_mul_add(m, f, vals[4], 60, vals[1])
    secs: int = natcls_mul_add(m, f, vals[5], 3600, secs_inner)
    v: int = e_call_rt(m, f, sym, ret, [days, secs, micros])
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_ctor_deque(m: IrMod, f: IrFn, env: Env, n: Node, sym: str, ret: str) -> int:
    # stage0 import_stdlib_coll.cpp：maxlen const 0 先发；kwargs maxlen 覆盖；
    # 2 个位置实参时第 2 个是 maxlen；再求 iterable（str 先转字符 list）；
    # 有 iterable → pa_deque_from_list(items, maxlen)，否则 pa_deque_new(maxlen)。
    # R64 runtime 补丁：stage0 import_stdlib_coll.cpp 改用 INT64_MIN 表示「省略 maxlen」
    #（显式 maxlen=0 是零容量，必须区分）；rt_deque.c 同口径。
    maxlen: int = e_const_int(m, f, 0 - 9223372036854775807 - 1)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kn2: str = gl[8:len(gl) - 1]
            if kn2 != "maxlen":
                unsup("collections.deque() 关键字 " + kn2)
            kvn2: list[Node] = n.groups[ig].kids
            if len(kvn2) != 1:
                unsup("collections.deque() 关键字形态")
            kat2: str = expr_type(m, env, kvn2[0])
            kav2: int = gen_expr(m, f, env, kvn2[0])
            # 显式 maxlen：可证非负常量直接用，否则归一到 -1（见 it_maxlen_check）。
            maxlen = it_maxlen_check(m, f, coerce(m, f, kav2, kat2, IR_INT), kvn2[0])
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 2:
        unsup("collections.deque() 实参过多")
    if len(args) == 2:
        a1ty: str = expr_type(m, env, args[1])
        a1v: int = gen_expr(m, f, env, args[1])
        maxlen = it_maxlen_check(m, f, coerce(m, f, a1v, a1ty, IR_INT), args[1])
    if len(args) == 0:
        v0: int = e_call_rt(m, f, "pa_deque_new", ret, [maxlen])
        natcls_push_ret(m, f, v0, ret)
        return v0
    items: int = gen_expr(m, f, env, args[0])
    v1: int = e_call_rt(m, f, "pa_deque_from_list", ret, [items, maxlen])
    natcls_push_ret(m, f, v1, ret)
    return v1


def natcls_modfn_gen(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    row: str = natcls_modfn_row(mod, member)
    if row == "":
        unsup("原生模块函数 " + mod + "." + member + " 未建模")
    p: list[str] = natcls_row_parts(row)
    sym: str = p[2]
    kinds: list[str] = mod_csv(p[3])
    ret: str = natcls_ret_text(p[4])
    if natcls_kw_count(n) != 0:
        unsup(mod + "." + member + "() 关键字实参未建模")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > len(kinds):
        unsup(mod + "." + member + "() 实参过多")
    argv: list[int] = []
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], kinds[i]))
        i += 1
    while i < len(kinds):
        k: str = kinds[i]
        if len(k) > 1 and k[len(k) - 1] == "0":
            argv.append(e_const_int(m, f, 0))
        else:
            unsup(mod + "." + member + "() 实参不足")
        i += 1
    if len(p[5]) > 1 and p[5][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[5][1:len(p[5])])))
    if mod == "re" and member == "findall" and re_lit_group_count(args[0]) >= 2:
        sym = "pa_re_findall_groups_str"
        ret = re_findall_ret_ty(m, env, n)
    v: int = e_call_rt(m, f, sym, ret, argv)
    natcls_push_ret(m, f, v, ret)
    return v


def natcls_modfn_ret_ty(m: IrMod, env: Env, n: Node, mod: str, member: str) -> str:
    if mod == "re" and member == "findall":
        return re_findall_ret_ty(m, env, n)
    row: str = natcls_modfn_row(mod, member)
    if row == "":
        return ""
    return natcls_ret_text(natcls_row_parts(row)[4])


def natcls_modfn_from_attr(fn0: Node) -> int:
    # call 的 callee 是 `mod.member` 形态：0=不是、1=原生类构造、2=原生模块函数。
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return 0
    mod: str = mod_node_module(fn0.kids[0])
    if mod == "":
        return 0
    nm: str = fn0.head[11:len(fn0.head) - 1]
    # R64 T-COV：subprocess.run 专路径（手工实参装配，lower_subprocess.py）。
    if sp_is_member(mod, nm) == 1:
        return 4
    if natcls_ctor_row(mod, nm) != "":
        return 1
    if natcls_modfn_row(mod, nm) != "":
        return 2
    # R60 T-COV B04：collections 构造型成员（返回 dict，不是原生类）。
    if coll_is_member(mod, nm) == 1:
        return 3
    return 0


def natcls_meth_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, recv_ty: str, attr: str) -> int:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        unsup("原生模块类方法 " + attr + " 未建模")
        return -1
    # R64 T-COV：Popen 方法面（wait/communicate/kill/terminate/send_signal）。
    if base == SP_POPEN_TY:
        return sp_popen_meth(m, f, env, n, fn0, attr)
    cls: str = natcls_row_parts(NAT_CLS[ci])[1]
    if base == "collections.deque":  # R60 T-COV B04：stage0 method_native.cpp Deque 分支
        return dq_meth_gen(m, f, env, n, fn0, attr)
    if base == "datetime" and attr == "replace":  # 特殊形态先处理，其余走数据表
        return natcls_meth_dt_replace(m, f, env, n, fn0)
    if cls == "Path":
        if attr == "read_text":
            return natcls_path_read_text(m, f, env, n, fn0)
        if attr == "write_text":
            return natcls_path_write_text(m, f, env, n, fn0)
        if attr == "mkdir":
            return natcls_path_mkdir(m, f, env, n, fn0)
        if attr == "unlink" or attr == "rmdir":
            return natcls_path_remove(m, f, env, n, fn0, attr)
        if attr == "joinpath":
            return natcls_path_joinpath(m, f, env, n, fn0)
    if cls == "Pattern":
        if attr == "search" or attr == "match" or attr == "fullmatch":
            mode: int = 0
            if attr == "match":
                mode = 1
            if attr == "fullmatch":
                mode = 2
            return natcls_pat_search(m, f, env, n, fn0, attr, mode)
        if attr == "sub" or attr == "subn":
            return natcls_pat_sub(m, f, env, n, fn0, attr)
        if attr == "split":
            return natcls_pat_split(m, f, env, n, fn0)
    if cls == "Match":
        if attr == "group":
            return natcls_match_group(m, f, env, n, fn0)
    if cls == "Path" and attr == "touch":
        # stage0：call_runtime(PathTouch, int) 后 return const_none()（结果丢弃）。
        if len(maybe_grp(n, "args:")) != 0 or natcls_kw_count(n) != 0:
            unsup("Path.touch() 不收实参")
        recv_t: int = gen_expr(m, f, env, fn0.kids[0])
        e_call_rt(m, f, "pa_path_touch", IR_INT, [recv_t])
        return e_const_none(m, f)
    row: str = natcls_meth_row(ci, attr)
    if row == "":
        unsup("原生模块类 " + base + " 没有方法 " + attr)
        return -1
    p: list[str] = natcls_row_parts(row)
    sym: str = p[3]
    kinds: list[str] = mod_csv(p[4])
    ret: str = p[5]
    push: int = int(p[6])
    if natcls_kw_count(n) != 0:
        unsup(base + "." + attr + "() 关键字实参未建模")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > len(kinds):
        unsup(base + "." + attr + "() 实参过多")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        argv.append(natcls_gen_arg(m, f, env, args[i], kinds[i]))
        i += 1
    while i < len(kinds):
        k: str = kinds[i]
        if len(k) > 1 and k[len(k) - 1] == "?":
            argv.append(e_const_int(m, f, 0))
        else:
            unsup(base + "." + attr + "() 实参不足")
        i += 1
    if len(p[7]) > 1 and p[7][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[7][1:len(p[7])])))
    v: int = e_call_rt(m, f, sym, ret, argv)
    if push == 1 and is_heap(ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def natcls_meth_ret_ty(recv_ty: str, attr: str) -> str:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        return ""
    if base == SP_POPEN_TY:
        return sp_popen_meth_ret(attr)
    cls: str = natcls_row_parts(NAT_CLS[ci])[1]
    # R60 T-COV B04：deque 方法返回类型。
    if base == "collections.deque":
        return dq_meth_ret(attr)
    if base == "datetime" and attr == "replace":
        return "datetime"
    if cls == "Path":
        if attr == "read_text":
            return IR_STR
        if attr == "write_text":
            return IR_INT
        if attr == "mkdir" or attr == "unlink" or attr == "rmdir":
            return IR_NONE
        if attr == "joinpath":
            return "pathlib.Path"
    if cls == "Pattern":
        if attr == "search" or attr == "match" or attr == "fullmatch":
            return "re.Match | None"
        if attr == "sub":
            return IR_STR
        if attr == "subn":
            return "tuple[str, int]"
        if attr == "split":
            return "list[str]"
    if cls == "Match" and attr == "group":
        return IR_STR
    row: str = natcls_meth_row(ci, attr)
    if row == "":
        return ""
    return natcls_row_parts(row)[5]


def natcls_attr_gen(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    row: str = natcls_attr_row(ci, attr)
    if row == "":
        unsup("原生模块类属性 " + attr + " 未建模")
        return -1
    p: list[str] = natcls_row_parts(row)
    recv: int = gen_expr(m, f, env, n.kids[0])
    argv: list[int] = [recv]
    if len(p[6]) > 1 and p[6][0:1] == "#":
        argv.append(e_const_int(m, f, int(p[6][1:len(p[6])])))
    ret: str = p[4]
    v: int = e_call_rt(m, f, p[3], ret, argv)
    if int(p[5]) == 1 and is_heap(ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def natcls_attr_ty(recv_ty: str, attr: str) -> str:
    base: str = natcls_strip_opt(recv_ty)
    ci: int = natcls_by_ty(base)
    if ci < 0:
        return ""
    row: str = natcls_attr_row(ci, attr)
    if row == "":
        return ""
    return natcls_row_parts(row)[4]


# ── 特殊方法形态 ──────────────────────────────────────────────────
def natcls_meth_dt_replace(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_native.cpp datetime.replace(**) 的字段列表装配：
    # list.new(6, 0) + 6 次 list.append(-1, 0) + 关键字 set(idx, v, 0)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("datetime.replace() 只收关键字实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    six: int = e_const_int(m, f, 6)
    zero: int = e_const_int(m, f, 0)
    fields: int = e_call_rt(m, f, "pa_list_new", "list[unknown]", [six, zero])
    rc_temp_push_borrowed(m, f, fields)
    neg1: int = e_const_int(m, f, -1)
    i: int = 0
    while i < 6:
        z2: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_list_append", [fields, neg1, z2])
        i += 1
    names: list[str] = ["year", "month", "day", "hour", "minute", "second"]
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            idx: int = -1
            j: int = 0
            while j < len(names):
                if names[j] == kn:
                    idx = j
                j += 1
            if idx < 0:
                unsup("datetime.replace() 关键字 " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("datetime.replace() 关键字形态")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            kav = coerce(m, f, kav, kat, IR_INT)
            iv: int = e_const_int(m, f, idx)
            zv: int = e_const_int(m, f, 0)
            e_call_rt_void(m, f, "pa_list_set", [fields, iv, kav, zv])
        ig += 1
    v: int = e_call_rt(m, f, "pa_datetime_replace", "datetime", [recv, fields])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_path_read_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("Path.read_text() 只收关键字实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    enc: int = e_const_int(m, f, 0)
    errs: int = e_const_int(m, f, 0)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            if kn != "encoding" and kn != "errors":
                unsup("Path.read_text() 关键字 " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.read_text() 关键字形态")
            kvt: str = expr_type(m, env, kvn[0])
            if kvt == IR_NONE:
                gen_expr(m, f, env, kvn[0])
            else:
                kvv: int = gen_expr(m, f, env, kvn[0])
                kvv = coerce(m, f, kvv, kvt, IR_STR)
                if kn == "encoding":
                    enc = kvv
                else:
                    errs = kvv
        ig += 1
    v: int = e_call_rt(m, f, "pa_path_read_text", IR_STR, [recv, enc, errs])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_path_write_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("Path.write_text() 需要 1 个位置实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.write_text() 关键字形态")
            gen_expr(m, f, env, kvn[0])
        ig += 1
    return e_call_rt(m, f, "pa_path_write_text", IR_INT, [recv, av])


def natcls_path_mkdir(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_native.cpp：mode/parents/exist_ok 三个 const 缺省先发
    #（0777 / 0 / 0），再按源序求值关键字并覆盖。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("Path.mkdir() 只收关键字实参")
    # R62 T-COV B05：stage0 求值序 = 接收者 → 常量缺省（param 序）→ 关键字实参。
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    mode: int = e_const_int(m, f, 511)
    parents: int = e_const_int(m, f, 0)
    exist_ok: int = e_const_int(m, f, 0)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.mkdir() 关键字形态")
            kat: str = expr_type(m, env, kvn[0])
            kav: int = gen_expr(m, f, env, kvn[0])
            if kn == "mode":
                mode = coerce(m, f, kav, kat, IR_INT)
            elif kn == "parents":
                parents = coerce(m, f, kav, kat, IR_BOOL)
            elif kn == "exist_ok":
                exist_ok = coerce(m, f, kav, kat, IR_BOOL)
            else:
                unsup("Path.mkdir() 关键字 " + kn)
        ig += 1
    e_call_rt_void(m, f, "pa_path_mkdir", [recv, mode, parents, exist_ok])
    return e_const_none(m, f)


def natcls_path_remove(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0：unlink/rmdir 没有 pa_path_* 入口 —— PathStr 取串后走 os.remove/rmdir。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0 or natcls_kw_count(n) != 0:
        unsup("Path." + attr + "() 不收实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    s: int = e_call_rt(m, f, "pa_path_str", IR_STR, [recv])
    rc_temp_push_borrowed(m, f, s)
    if attr == "unlink":
        e_call_rt_void(m, f, "pa_os_remove", [s])
    else:
        e_call_rt_void(m, f, "pa_os_rmdir", [s])
    return e_const_none(m, f)


def natcls_path_joinpath(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0：逐个实参链式 pa_path_join；0 个实参返回接收者本身（不复制）。
    if natcls_kw_count(n) != 0:
        unsup("Path.joinpath() 不收关键字实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    cur: int = recv
    copy: int = -1
    i: int = 0
    while i < len(args):
        s: int = natcls_gen_path_arg(m, f, env, args[i])
        cur = e_call_rt(m, f, "pa_path_join", "pathlib.Path", [cur, s])
        rc_temp_push_borrowed(m, f, cur)
        copy = cur
        i += 1
    if copy < 0:
        return recv
    return copy


def natcls_pat_search(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str, mode: int) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Pattern." + attr + "() 不收关键字实参")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("re.Pattern." + attr + "() 需要 1 个实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    mv: int = e_const_int(m, f, mode)
    v: int = e_call_rt(m, f, "pa_re_search", "re.Match | None", [recv, av, mv])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_pat_sub(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Pattern." + attr + "() 不收关键字实参")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 2 or len(args) > 3:
        unsup("re.Pattern." + attr + "() 需要 2~3 个实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tv: int = -1
    cnt: int = -1
    if attr == "sub":
        # stage0 method_misc.cpp Pattern.sub：求值序 text → count 默认 → repl
        # （函数替换分支要晚到 repl 才知道类型），实参 IR 序仍是 recv/repl/text/count。
        tty: str = expr_type(m, env, args[1])
        tv = coerce(m, f, gen_expr(m, f, env, args[1]), tty, IR_STR)
        cnt = e_const_int(m, f, 0)
        if len(args) == 3:
            cty: str = expr_type(m, env, args[2])
            cnt = coerce(m, f, gen_expr(m, f, env, args[2]), cty, IR_INT)
    rty: str = expr_type(m, env, args[0])
    if rty != IR_STR:
        unsup("re.Pattern." + attr + "() repl 非 str（函数替换未建模）")
    rv: int = gen_expr(m, f, env, args[0])
    if attr != "sub":
        # subn：repl → text → count（stage0 method_misc.cpp 同序）。
        tty2: str = expr_type(m, env, args[1])
        tv = coerce(m, f, gen_expr(m, f, env, args[1]), tty2, IR_STR)
        cnt = e_const_int(m, f, 0)
        if len(args) == 3:
            cty2: str = expr_type(m, env, args[2])
            cnt = coerce(m, f, gen_expr(m, f, env, args[2]), cty2, IR_INT)
    if attr == "subn":
        v2: int = e_call_rt(m, f, "pa_re_subn", "tuple[str, int]", [recv, rv, tv, cnt])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    v: int = e_call_rt(m, f, "pa_re_sub", IR_STR, [recv, rv, tv, cnt])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_pat_split(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Pattern.split() 不收关键字实参")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("re.Pattern.split() 需要 1~2 个实参")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tty: str = expr_type(m, env, args[0])
    tv: int = gen_expr(m, f, env, args[0])
    tv = coerce(m, f, tv, tty, IR_STR)
    ms: int = e_const_int(m, f, 0)
    if len(args) == 2:
        mty: str = expr_type(m, env, args[1])
        mvv: int = gen_expr(m, f, env, args[1])
        ms = coerce(m, f, mvv, mty, IR_INT)
    v: int = e_call_rt(m, f, "pa_re_split", "list[str]", [recv, tv, ms])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_match_group(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Match.group() 不收关键字实参")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("re.Match.group() 多组元组形态未建模")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        if aty == IR_STR:
            v: int = e_call_rt(m, f, "pa_re_group_str", IR_STR, [recv, av])
            rc_temp_push_borrowed(m, f, v)
            return v
        av = coerce(m, f, av, aty, IR_INT)
        v2: int = e_call_rt(m, f, "pa_re_group", IR_STR, [recv, av])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    z: int = e_const_int(m, f, 0)
    v3: int = e_call_rt(m, f, "pa_re_group", IR_STR, [recv, z])
    rc_temp_push_borrowed(m, f, v3)
    return v3


def natcls_str_conv_fn(ty: str) -> str:
    # str(x) / print(x) 的 stage0 convert_to/print_value 分派（原生类分支）。
    if ty == "datetime":
        return "pa_datetime_str"
    if ty == "timedelta":
        return "pa_timedelta_str"
    if ty == "pathlib.Path":
        return "pa_path_str"
    return ""


def natcls_fmt_fn(ty: str) -> str:
    # f-string FormattedValue：Path 先 pa_path_str 再按 str 格式化（其余未知）。
    if ty == "pathlib.Path":
        return "str"
    return ""


def natcls_scan_modfn_ty(row: str) -> str:
    return natcls_modfn_ty_text(natcls_row_parts(row))


# ── expr_type 早期分派助手（把 hook 压到 2~3 行，保持 lower_expr.py <=1200 行）──
def natcls_binop_ret(op: str, lt: str, rt: str) -> str:
    # Path / str 的结果类型（其余运算符/类型返回 "" 交给既有数值域判定）。
    if op == "/" and lt == "pathlib.Path" and rt == IR_STR:
        return "pathlib.Path"
    return ""


def natcls_callee_ret(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    # callee 是 `mod.Cls(...)`（构造）或 `mod.fn(...)`（原生模块函数）时的静态结果
    # 类型；都不是返回 ""。R60：k==3 是 collections 构造型成员（结果类型看实参）。
    k: int = natcls_modfn_from_attr(fn0)
    if k == 1:
        return natcls_ir_ty(mod_node_module(fn0.kids[0]),
                            fn0.head[11:len(fn0.head) - 1])
    if k == 2:
        return natcls_modfn_ret_ty(m, env, n, mod_node_module(fn0.kids[0]),
                                   fn0.head[11:len(fn0.head) - 1])
    if k == 3:
        return coll_ret_ty(m, env, n, fn0.head[11:len(fn0.head) - 1])
    if k == 4:
        return sp_call_ret(m, env, n, fn0)
    return ""


def natcls_imp_call_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    # from-import 绑定名调用：原生类构造 → 类类型；原生模块函数 → 返回类型。
    # R60：collections 构造型成员的结果类型看实参。
    cm: str = coll_imp_member(cnm)
    if cm != "":
        return coll_ret_ty(m, env, n, cm)
    ci: int = natcls_imp_cls_find(cnm)
    if ci >= 0:
        return natcls_ir_ty(NAT_IMP_M[ci], NAT_IMP_C[ci])
    fi: int = natcls_imp_fn_find(cnm)
    if fi >= 0:
        return natcls_modfn_ret_ty(m, env, n, NAT_IMP_FN_M[fi], NAT_IMP_FN_N[fi])
    return ""


# ── gen 侧早期分派助手（把 hook 压到 2~3 行，保持 lower_call.py <=1200 行）──
def natcls_callee_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # call 的 callee 是 mod.Cls / mod.fn 时直接降级；-1 = 不归本段管（回落）。
    k: int = natcls_modfn_from_attr(fn0)
    if k == 0:
        return -1
    mod: str = mod_node_module(fn0.kids[0])
    nm: str = fn0.head[11:len(fn0.head) - 1]
    if k == 1:
        return natcls_ctor_gen(m, f, env, n, mod, nm)
    if k == 3:
        return coll_gen(m, f, env, n, nm)
    if k == 4:
        return sp_call_gen(m, f, env, n, fn0)
    return natcls_modfn_gen(m, f, env, n, mod, nm)


def natcls_imp_gen(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    # from-import 绑定名调用（原生类构造 / 原生模块函数）；-1 = 不归本段管。
    cm: str = coll_imp_member(cnm)
    if cm != "":
        return coll_gen(m, f, env, n, cm)
    ci: int = natcls_imp_cls_find(cnm)
    if ci >= 0:
        return natcls_ctor_gen(m, f, env, n, NAT_IMP_M[ci], NAT_IMP_C[ci])
    fi: int = natcls_imp_fn_find(cnm)
    if fi >= 0:
        return natcls_modfn_gen(m, f, env, n, NAT_IMP_FN_M[fi], NAT_IMP_FN_N[fi])
    return -1


def natcls_str_conv_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    # str(原生类实例)：stage0 convert_to 的 pa_datetime_str/pa_timedelta_str/
    # pa_path_str；-1 = 不是原生类（回落既有分支）。
    fn: str = natcls_str_conv_fn(natcls_strip_opt(ty))
    if fn == "":
