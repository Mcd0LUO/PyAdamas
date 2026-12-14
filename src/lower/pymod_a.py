# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymod_a.py —— R74 从 lower_pymod.py 尾段切出（原行 1191-1202：
# from-import 绑定表；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_pymod.py → lower_pymod_a.py → lower_pymodimp.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def pymod_call_bound(m: IrMod, f: IrFn, env: Env, n: Node, fr: int) -> int:
    # from-import 函数绑定调用：callee = 模块级绑定槽（import 语句处已初始化为
    # 模块函数的 extern 全局值），其余实参绑定/默认值补全与 pymod_call 同口径。
    nm: str = PY_FROM_N[fr]
    gi: int = gfind(m, nm)
    if gi < 0:
        # R66 B03：函数内 from-import 绑定在局部槽（-slot-2 编码交给 pymod_call）。
        si: int = fn_slot_find(f, nm)
        if si < 0:
            unsup("from-import " + nm + " (绑定全局缺失)")
        return pymod_call(m, f, env, n, PY_FROM_MOD[fr], PY_FROM_MEM[fr], -si - 2)
    return pymod_call(m, f, env, n, PY_FROM_MOD[fr], PY_FROM_MEM[fr], gi)


# ── 状态表（仅本段使用；每次 lower_module_ir 开头 pymod_reset）──────────
# 模块表：src/driver/modules.cpp 的 ModuleKind::Python 条目机械副本。
PYMOD_N: list[str] = [
    "__future__",
    "abc",
    "argparse",
    "base64",
    "binascii",
    "bisect",
    "codecs",
    "calendar",
    "configparser",
    "difflib",
    "contextlib",
    "csv",
    "copy",
    "dataclasses",
    "decimal",
    "fnmatch",
    "enum",
    "errno",
    "fractions",
    "glob",
    "gzip",
    "_gzipio",
    "getpass",
    "hashlib",
    "heapq",
    "hmac",
    "linalg",
    "logging",
    "queue",
    "shutil",
    "platform",
    "pprint",
    "secrets",
    "shlex",
    "stat",
    "statistics",
    "struct",
    "string",
    "tarfile",
    "tempfile",
    "textwrap",
    "traceback",
    "typing",
    "weakref",
    "threading",
    "uuid",
    "zipfile",
    "zlib",
    "urllib",
    "urllib.error",
    "urllib.parse",
    "urllib.request",
    "collections.abc",
    "io",
    # R60 T-COV B04：itertools 是 NativePython（原生成员见 lower_itertools.py）。
    "itertools",
    "functools",
]
PYMOD_S: list[str] = [
    "__future__.py",
    "abc.py",
    "argparse.py",
    "base64.py",
    "binascii.py",
    "bisect.py",
    "codecs.py",
    "calendar.py",
    "configparser.py",
    "difflib.py",
    "contextlib.py",
    "csv.py",
    "copy.py",
    "dataclasses.py",
    "decimal.py",
    "fnmatch.py",
    "enum.py",
    "errno.py",
    "fractions.py",
    "glob.py",
    "gzip.py",
    "_gzipio.py",
    "getpass.py",
    "hashlib.py",
    "heapq.py",
    "hmac.py",
    "linalg.py",
    "logging.py",
    "queue.py",
    "shutil.py",
    "platform.py",
    "pprint.py",
    "secrets.py",
    "shlex.py",
    "stat.py",
    "statistics.py",
    "struct.py",
    "string.py",
    "tarfile.py",
    "tempfile.py",
    "textwrap.py",
    "traceback.py",
    "typing.py",
    "weakref.py",
    "threading.py",
    "uuid.py",
    "zipfile.py",
    "zlib.py",
    "urllib/__init__.py",
    "urllib/error.py",
    "urllib/parse.py",
    "urllib/request.py",
    "collections/abc.py",
    "io.py",
    "itertools.py",
    "functools.py",
]
PY_ALIAS_N: list[str] = []
PY_ALIAS_M: list[str] = []
PY_ITEM_N: list[str] = []
PY_ITEM_B: list[str] = []
PY_IMPORT_POOL: list[str] = []
PY_LOADED: list[str] = []
PY_ROOTS: list[str] = []
PY_RES_M: list[str] = []
PY_RES_N: list[str] = []
PY_FN_KEY: list[str] = []
PY_FN_PARAMS: list[list[str]] = []
PY_FN_DEFS: list[list[str]] = []
PY_FN_PNAMES: list[list[str]] = []
PY_FN_RET: list[str] = []
PY_CNST_KEY: list[str] = []
PY_CNST_TY: list[str] = []
PY_CLS_KEY: list[str] = []
PY_FROM_N: list[str] = []
PY_FROM_MOD: list[str] = []
PY_FROM_MEM: list[str] = []
PY_FROM_KIND: list[int] = []
PY_FROM_TY: list[str] = []

# R82：模块注解的 from-import 局部绑定表（pymod_extract 期间有效；仅注解解析用）。
PY_ANN_LOC_N: list[str] = []
PY_ANN_LOC_M: list[str] = []
PY_ANN_SRC: list[str] = []
PY_ANN_CLS: list[str] = []
PY_ANN_SAVE: list[int] = []

def pymod_ann_reset() -> None:
    while len(PY_ANN_LOC_N) > 0:
        PY_ANN_LOC_N.pop()
        PY_ANN_LOC_M.pop()
    while len(PY_ANN_SRC) > 0:
        PY_ANN_SRC.pop()
    while len(PY_ANN_CLS) > 0:
        PY_ANN_CLS.pop()
    while len(PY_ANN_SAVE) > 0:
        PY_ANN_SAVE.pop()

def pymod_ann_local_add(nm: str, mod: str) -> None:
    i: int = PY_ANN_SAVE[len(PY_ANN_SAVE) - 2]
    while i < len(PY_ANN_LOC_N):
        if PY_ANN_LOC_N[i] == nm:
            PY_ANN_LOC_M[i] = mod
            return
        i += 1
    PY_ANN_LOC_N.append(nm)
    PY_ANN_LOC_M.append(mod)

def pymod_ann_local_ty(nm: str) -> str:
    # 只读回退：本模块 from-import 的类名（被导入模块可能尚未加载）。只读该模块
    # 源码确认有同名 class，不登记全局表、不递归 import（不会成环）。缓存键用
    # 解析后的源路径，避免不同 roots 下同名模块互相污染。
    if len(PY_ANN_SAVE) < 2:
        return ""
    i: int = PY_ANN_SAVE[len(PY_ANN_SAVE) - 2]
    mod: str = ""
    while i < len(PY_ANN_LOC_N):
        if PY_ANN_LOC_N[i] == nm:
            mod = PY_ANN_LOC_M[i]
        i += 1
    if mod == "" or len(PY_ANN_SRC) == 0:
        return ""
    sp: str = pymod_find_source(PY_ANN_SRC[len(PY_ANN_SRC) - 1], mod)
    if sp == "":
        return ""
    key: str = sp + ":" + nm
    i = 0
    while i < len(PY_ANN_CLS):
        if PY_ANN_CLS[i] == key:
            return nm
        i += 1
    src: str = read_source(sp)
    tree: Node = parse_source(src)
    if tree.kind != "SEQ" or tree.head != "Module":
        return ""
    i = 0
    while i < len(tree.kids):
        st: Node = tree.kids[i]
        if st.kind == "CLASSDEF" and head_args(st.head) == nm:
            PY_ANN_CLS.append(key)
            return nm
        i += 1
    return ""

def pymod_ann_scope_push(srcpath: str, stmts: list[Node]) -> None:
    PY_ANN_SAVE.append(len(PY_ANN_LOC_N))
    PY_ANN_SAVE.append(len(PY_ANN_SRC))
    PY_ANN_SRC.append(srcpath)
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
            modf: str = st.head[11:len(st.head) - 1]
            if pymod_is_module(modf) == 1:
                j: int = 0
                while j < len(st.labels):
                    pymod_ann_local_add(st.labels[j], modf)
                    j += 1
        i += 1

def pymod_ann_scope_pop() -> None:
    s0: int = PY_ANN_SAVE.pop()
    n0: int = PY_ANN_SAVE.pop()
    while len(PY_ANN_LOC_N) > n0:
        PY_ANN_LOC_N.pop()
        PY_ANN_LOC_M.pop()
    while len(PY_ANN_SRC) > s0:
        PY_ANN_SRC.pop()

# R89：模块级 dict 字面量常量的键/值域（errno.errorcode = {1: "EPERM", ...}）。
# stage0 口径：dict 字面量的键/值域由逐项 join 得出（typecheck dict 字面量定型）。
# 「键域含 unknown」= 待填的洞（refine_empty_globals），不能当常量导出；
# 「**解包」来源的 dict 键域不可静态定，同样不登记。
def pymod_dict_const_ty(n: Node) -> str:
    kt: str = ""
    vt: str = ""
    seen: int = 0
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            # ** 解包：键域来自解包源，静态不可定 -> 不是常量。
            return ""
        if lab != "key:":
            gi += 1
            continue
        kn: Node = n.groups[gi].kids[0]
        gi += 1
        if gi >= len(n.groups):
            return ""
        vn: Node = n.groups[gi].kids[0]
        gi += 1
        kty: str = pymod_literal_elem_ty(kn)
        vty2: str = pymod_literal_elem_ty(vn)
        if kty == "" or vty2 == "":
            return ""
        if seen == 0:
            kt = kty
            vt = vty2
        else:
            kt = join_elem_ty(kt, kty)
            vt = join_elem_ty(vt, vty2)
        seen = 1
    if seen == 0:
        return ""
    if kt == "unknown" or vt == "unknown":
        return ""
    return "dict[" + kt + ", " + vt + "]"

def pymod_literal_elem_ty(n: Node) -> str:
    # dict 字面量项的标量域：只认 int/str/float/bool/None 常量；
    # 其它表达式（非字面量）不可静态定 -> 空串（不是常量）。
    e: str = pymod_default_enc(n)
    if e == "" or e == "x":
        return ""
    t: str = pymod_default_ty(e)
    if t == "" or t == IR_NONE:
        return ""
    return t

# ── R89：functools NativePython 成员（stage0 src/lower/module/import_misc.cpp）──
# functools 在 stage0 是 ModuleKind::NativePython：原生名字（reduce/wraps/
# partial/lru_cache，builtin_sigs.cpp）优先；扩展层 stdlib/functools.py 的
# 名字（cache/update_wrapper/cmp_to_key/WRAPPER_*）走 pymod 模块接口。
FT_GLOB: list[str] = [
    "reduce|func(unknown, unknown, unknown=?) -> unknown",
    "wraps|func(unknown) -> unknown",
    "partial|func(*unknown) -> unknown",
    "lru_cache|func(*unknown) -> unknown",
]

# from functools import <原生成员> 的绑定名 → 成员名。
FT_IMP_N: list[str] = []
FT_IMP_M: list[str] = []


def ft_native_member(member: str) -> int:
    i: int = 0
    while i < len(FT_GLOB):
        if mod_row_parts(FT_GLOB[i])[0] == member:
            return 1
        i += 1
    return 0


def ft_glob_ty(member: str) -> str:
    i: int = 0
    while i < len(FT_GLOB):
        p: list[str] = mod_row_parts(FT_GLOB[i])
        if p[0] == member:
            return p[1]
        i += 1
    return ""


def ft_imp_add(bind: str, member: str) -> None:
    i: int = 0
    while i < len(FT_IMP_N):
        if FT_IMP_N[i] == bind:
            FT_IMP_M[i] = member
            return
        i += 1
    FT_IMP_N.append(bind)
    FT_IMP_M.append(member)


def ft_imp_find(bind: str) -> int:
    i: int = 0
    while i < len(FT_IMP_N):
        if FT_IMP_N[i] == bind:
            return i
        i += 1
    return -1


def ft_imp_member(bind: str) -> str:
    i: int = ft_imp_find(bind)
    if i < 0:
        return ""
    return FT_IMP_M[i]


def ft_reset() -> None:
    while len(FT_IMP_N) > 0:
        FT_IMP_N.pop()
        FT_IMP_M.pop()
    while len(FT_W_KIND) > 0:
        FT_W_KIND.pop()
        FT_W_IDX.pop()
        FT_W_LABEL.pop()
        FT_W_RET.pop()
        FT_W_PT.pop()
        FT_W_BOUND.pop()
        FT_W_META.pop()
        FT_W_SIG.pop()
        FT_W_FTY.pop()
        FT_W_LINE.pop()
    while len(FT_NODE_N) > 0:
        FT_NODE_N.pop()
        FT_NODE_P.pop()
    while len(FT_BIND_N) > 0:
        FT_BIND_N.pop()
        FT_BIND_FI.pop()


class FtSig:
    def __init__(self) -> None:
        self.param_ty: list[str] = []
        self.pnames: list[str] = []
        self.kinds: list[int] = []
        self.defs: list[Node] = []
        self.ret: str = ""


class FtPlan:
    def __init__(self) -> None:
        self.bound: list[int] = []
        self.orig_ty: list[str] = []
        self.sig: FtSig = FtSig()


# 合成包装函数的计划表（partial / lru_cache）。索引 = 计划号；函数体在
# lower_module_ir 收尾时按计划序追加到 m.funcs（真实函数下标不受影响）。
FT_W_KIND: list[int] = []
FT_W_IDX: list[int] = []
FT_W_LABEL: list[str] = []
FT_W_RET: list[str] = []
FT_W_PT: list[list[str]] = []
FT_W_BOUND: list[list[int]] = []
FT_W_META: list[int] = []
FT_W_SIG: list[FtSig] = []
FT_W_FTY: list[str] = []
FT_W_LINE: list[int] = []

# 表达式节点 → 计划号（partial 调用的结果签名，供外层 partial/赋值使用）。
FT_NODE_N: list[Node] = []
FT_NODE_P: list[int] = []

# 变量名 → 包装函数签名元数据下标（m.fn_* 表）：partial 结果与 lru 装饰名。
FT_BIND_N: list[str] = []
FT_BIND_FI: list[int] = []


def ft_node_plan(n: Node) -> int:
    i: int = 0
    while i < len(FT_NODE_N):
        if FT_NODE_N[i] is n:
            return FT_NODE_P[i]
        i += 1
    return -1


def ft_node_set_plan(n: Node, p: int) -> None:
    i: int = ft_node_plan(n)
    if i >= 0:
        FT_NODE_P[i] = p
        return
    FT_NODE_N.append(n)
    FT_NODE_P.append(p)


def ft_bind_add(nm: str, fi: int) -> None:
    i: int = 0
    while i < len(FT_BIND_N):
        if FT_BIND_N[i] == nm:
            FT_BIND_FI[i] = fi
            return
        i += 1
    FT_BIND_N.append(nm)
    FT_BIND_FI.append(fi)


def ft_bind_fi(nm: str) -> int:
    i: int = 0
    while i < len(FT_BIND_N):
        if FT_BIND_N[i] == nm:
            return FT_BIND_FI[i]
        i += 1
    return -1


def ft_wrap_fidx(m: IrMod) -> int:
    # 所有合成包装函数排在真实函数之后（m.fn_scan_count = precompute 定稿的
    # 真实函数槽总数）；收尾时按计划序 append，下标稳定。
    return m.fn_scan_count + len(FT_W_KIND)


def ft_default_node(m: IrMod, fi: int, idx: int) -> Node:
    return call_default_node(m, fi, idx)


def ft_sig_text(sig: FtSig) -> str:
    parts: list[str] = []
    kw_started: int = 0
    i: int = 0
    while i < len(sig.param_ty):
        if sig.kinds[i] == 1 and kw_started == 0:
            parts.append("*")
            kw_started = 1
        t: str = sig.param_ty[i]
        if sig.defs[i].kind != "":
            t += "=?"
        parts.append(t)
        i += 1
    return ty_func(parts, sig.ret)


def ft_sig_from_fi(m: IrMod, fi: int) -> FtSig:
    sig: FtSig = FtSig()
    meta: list[int] = fn_meta(m, fi)
    if meta[2] == 1 or meta[3] == 1:
        unsup("functools 包装需要固定签名（不支持 *args/**kwargs）")
    sig.param_ty = m.fn_params[fi - 1]
    sig.pnames = fn_pnames_of(m, fi)
    npos: int = meta[0]
    nkw: int = meta[1]
    i: int = 0
    while i < npos:
        sig.kinds.append(0)
        i += 1
    i = 0
    while i < nkw:
        sig.kinds.append(1)
        i += 1
    i = 0
    while i < npos + nkw:
        sig.defs.append(ft_default_node(m, fi, i))
        i += 1
    sig.ret = m.fn_rets[fi - 1]
    if sig.ret == "":
        sig.ret = "unknown"
    return sig


def ft_meta_node(sig: FtSig, line: int) -> Node:
    n: Node = new_node("FUNCDEF", "FunctionDef(__pa_synth)")
    n.line = line
    # kw_defaults 默认是共享空表哨兵（全 selfhost 禁止 .append）；合成节点要
    # 自己的表，先换新 list。
    n.kw_defaults = []
    i: int = 0
    while i < len(sig.param_ty):
        a: ArgRec = ArgRec()
        a.name = sig.pnames[i]
        if sig.kinds[i] == 1:
            a.kind = "kwonly"
        else:
            a.kind = "arg"
        a.ann = empty_node()
        n.args_info.append(a)
        i += 1
    i = 0
    while i < len(sig.param_ty):
        lab: str = ""
        if sig.defs[i].kind != "":
            if sig.kinds[i] == 1:
                lab = "kwd"
            else:
                lab = "posd"
        n.labels.append(lab)
        i += 1
    # 位置默认值只取尾部（Python 语法保证默认值在尾）；kw_defaults 按
    # fnval_default_node 的尾对齐规则只放有默认值的 kwonly。
    last_def: int = -1
    i = 0
    while i < len(sig.param_ty):
        if sig.kinds[i] == 0 and sig.defs[i].kind != "":
            last_def = i
        i += 1
    i = 0
    while i <= last_def:
        if sig.kinds[i] == 0:
            n.defaults.append(sig.defs[i])
        i += 1
    i = 0
    while i < len(sig.param_ty):
        if sig.kinds[i] == 1 and sig.defs[i].kind != "":
            n.kw_defaults.append(sig.defs[i])
        i += 1
    return n


def ft_meta_add(m: IrMod, hidden: str, sig: FtSig, line: int, fidx: int) -> int:
    if sig.ret == "":
        sig.ret = "unknown"
    n: Node = ft_meta_node(sig, line)
    m.fn_names.append(hidden)
    m.fn_params.append(sig.param_ty)
    m.fn_rets.append(sig.ret)
    m.fn_call_rets.append(sig.ret)
    m.fn_ret_null.append(0)
    m.fn_expected.append(fidx)
    m.fn_async.append(0)
    m.fn_gen.append(0)
    m.fn_gen_pending.append(0)
    m.fn_nodes.append(n)
    m.fn_lines.append(line)
    return len(m.fn_names)

# ── partial 计划与闭包合成 ───────────────────────────────────────────
def ft_call_member(n: Node) -> str:
    # CALL 节点是 functools.<原生成员> / from functools import 绑定名时返回
    # 成员名；否则 ""。
    if n.kind != "CALL":
        return ""
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    h: Node = fk[0]
    if h.kind == "BIN" and h.head[0:11] == "Attribute(.":
        if len(h.kids) == 1 and pymod_node_module(h.kids[0]) == "functools":
            mem: str = h.head[11:len(h.head) - 1]
            if ft_native_member(mem) == 1:
                return mem
    if h.kind == "LEAF" and h.head[0:5] == "Name(":
        return ft_imp_member(head_args(h.head))
    return ""


def ft_callee_sig(m: IrMod, env: Env, node: Node) -> FtSig:
    p: int = ft_node_plan(node)
    if p >= 0:
        return FT_W_SIG[p]
    if node.kind == "CALL":
        mem: str = ft_call_member(node)
        if mem == "partial":
            return ft_partial_plan(m, env, node).sig
        return FtSig()
    if node.kind == "LEAF" and node.head[0:5] == "Name(":
        nm: str = head_args(node.head)
        bfi: int = ft_bind_fi(nm)
        if bfi > 0:
            return ft_sig_from_fi(m, bfi)
        fni: int = fn_find(m, nm)
        if fni > 0:
            return ft_sig_from_fi(m, fni)
    return FtSig()


def ft_partial_plan(m: IrMod, env: Env, n: Node) -> FtPlan:
    plan: FtPlan = FtPlan()
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        unsup("functools.partial() expects at least 1 argument")
    orig: FtSig = ft_callee_sig(m, env, args[0])
    if len(orig.param_ty) == 0 and orig.ret == "":
        unsup("functools.partial() requires a function with a known signature")
    plan.orig_ty = orig.param_ty
    npos: int = 0
    i: int = 0
    while i < len(orig.kinds):
        if orig.kinds[i] == 0:
            npos += 1
        i += 1
    nb: int = len(orig.param_ty)
    bound: list[int] = []
    i = 0
    while i < nb:
        bound.append(0)
        i += 1
    extra: int = len(args) - 1
    if extra > npos:
        unsup("functools.partial() takes at most " + str(npos) + " positional arguments")
    i = 0
    while i < extra:
        bound[i] = 1
        plan.bound.append(i)
        i += 1
    i = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        lab: str = g.label
        if lab[0:8] != "keyword " or lab == "args:":
            i += 1
            continue
        if lab == "keyword **:":
            unsup("functools.partial() does not support ** expansion")
        kn: str = lab[8:len(lab) - 1]
        ki: int = -1
        j: int = 0
        while j < nb:
            if orig.pnames[j] == kn:
                ki = j
                break
            j += 1
        if ki < 0:
            unsup("functools.partial() got an unexpected keyword argument '" + kn + "'")
        if bound[ki] == 1:
            unsup("functools.partial() got multiple values for argument '" + kn + "'")
        bound[ki] = 1
        plan.bound.append(ki)
        i += 1
    i = 0
    while i < nb:
        if bound[i] == 0:
            plan.sig.param_ty.append(orig.param_ty[i])
            plan.sig.pnames.append(orig.pnames[i])
            plan.sig.kinds.append(orig.kinds[i])
            if i < len(orig.defs):
                plan.sig.defs.append(orig.defs[i])
            else:
                plan.sig.defs.append(empty_node())
        i += 1
    plan.sig.ret = orig.ret
    return plan


def ft_partial_ret(m: IrMod, env: Env, n: Node) -> str:
    try:
        plan: FtPlan = ft_partial_plan(m, env, n)
        return ft_sig_text(plan.sig)
    except ValueError:
        return "unknown"


def ft_make_cell(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # stage0 make_cell_value：retain_elem(v) → MakeList；返回新 cell（进临时栈）。
    ok: int = own_kind_of(ty)
    if ok == 1:
        rc_inc(m, f, v)
    elif ok == 2:
        rc_inc_unknown(m, f, v)
    cty: str = "list[" + ty + "]"
    cell: int = e_list_new(m, f, [v], cty)
    rc_temp_push(m, f, cell)
    return cell


def ft_partial_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        unsup("functools.partial() expects at least 1 argument")
    # 求值序：f，然后位置绑定实参，最后关键字绑定实参（stage0 同序）。
    fv: int = gen_expr(m, f, env, args[0])
    plan: FtPlan = ft_partial_plan(m, env, n)
    nb: int = len(plan.bound)
    bvals: list[int] = []
    i: int = 0
    while i < len(args) - 1 and i < nb:
        aty: str = expr_type(m, env, args[i + 1])
        av: int = gen_expr(m, f, env, args[i + 1])
        want: str = plan.orig_ty[plan.bound[i]]
        bvals.append(coerce(m, f, av, aty, want))
        i += 1
    j: int = 0
    while j < len(n.groups):
        g: Group = n.groups[j]
        lab: str = g.label
        if lab[0:8] == "keyword " and lab != "args:" and lab != "keyword **:":
            if i < nb:
                vn: Node = g.kids[0]
                aty2: str = expr_type(m, env, vn)
                av2: int = gen_expr(m, f, env, vn)
                want2: str = plan.orig_ty[plan.bound[i]]
                bvals.append(coerce(m, f, av2, aty2, want2))
                i += 1
        j += 1
    if len(bvals) == 0:
        return fv
    p: int = len(FT_W_KIND)
    fidx: int = ft_wrap_fidx(m)
    sig: FtSig = plan.sig
    hidden: str = "__pa_partial_" + str(p)
    meta: int = ft_meta_add(m, hidden, sig, n.line, fidx)
    FT_W_KIND.append(1)
    FT_W_IDX.append(fidx)
    FT_W_LABEL.append(hidden)
    FT_W_RET.append(sig.ret)
    FT_W_PT.append(plan.orig_ty)
    FT_W_BOUND.append(plan.bound)
    FT_W_META.append(meta)
    FT_W_SIG.append(sig)
    fty: str = expr_type(m, env, args[0])
    if fty[0:5] != "func(":
        unsup("functools.partial() requires a function with a known signature")
    FT_W_FTY.append(fty)
    FT_W_LINE.append(n.line)
    fnty: str = ft_sig_text(sig)
    code: int = fn_def(m, f, IR_INT, "func.code f" + str(fidx))
    ncap: int = e_const_int(m, f, 1 + len(bvals))
    cl: int = e_call_rt(m, f, "pa_closure_new", fnty, [code, ncap])
    rc_temp_push_borrowed(m, f, cl)
    fcell: int = ft_make_cell(m, f, fv, fty)
    rc_inc(m, f, fcell)
    e_field_set(m, f, cl, 16, fcell)
    i = 0
    while i < len(bvals):
        bty: str = plan.orig_ty[plan.bound[i]]
        cell: int = ft_make_cell(m, f, bvals[i], bty)
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * (i + 1), cell)
        i += 1
    ft_node_set_plan(n, p)
    return cl


def ft_assign_hook(m: IrMod, n: Node, valnode: Node) -> None:
    # p = partial(f, ...) / p = <已绑定 partial 值>：登记变量名 → 包装签名
    # 元数据，供后续调用点的关键字/默认值绑定使用（静态类型文本不带形参名）。
    p: int = ft_node_plan(valnode)
    if p < 0 and valnode.kind == "LEAF" and valnode.head[0:5] == "Name(":
        bfi: int = ft_bind_fi(head_args(valnode.head))
        if bfi > 0:
            i: int = 0
            while i < len(n.groups):
                if n.groups[i].label == "target:":
                    tg: Node = n.groups[i].kids[0]
                    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                        ft_bind_add(head_args(tg.head), bfi)
                i += 1
            return
    if p < 0:
        return
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == "target:":
            tg: Node = n.groups[i].kids[0]
            if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                ft_bind_add(head_args(tg.head), FT_W_META[p])
        i += 1


# ── 函数装饰器：@wraps 恒等摘除 / @lru_cache 合成缓存包装 ──────────────
def ft_dec_head(d: Node) -> Node:
    if d.kind == "CALL":
        fk: list[Node] = maybe_grp(d, "func:")
        if len(fk) == 1:
            return fk[0]
    return d


def ft_dec_member(d: Node) -> str:
    h: Node = ft_dec_head(d)
    if h.kind == "BIN" and h.head[0:11] == "Attribute(.":
        if len(h.kids) == 1 and pymod_node_module(h.kids[0]) == "functools":
            return h.head[11:len(h.head) - 1]
        return ""
    if h.kind == "LEAF" and h.head[0:5] == "Name(":
        nm: str = head_args(h.head)
        r: int = pymod_from_row(nm)
        if r >= 0 and PY_FROM_MOD[r] == "functools":
            return PY_FROM_MEM[r]
    return ""


def ft_decorators_ok(n: Node) -> int:
    seen: int = 0
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                mem: str = ft_dec_member(n.groups[i].kids[j])
                if mem != "wraps" and mem != "lru_cache":
                    return 0
                seen = 1
                j += 1
        i += 1
    return seen


def ft_has_lru_decorator(n: Node) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                if ft_dec_member(n.groups[i].kids[j]) == "lru_cache":
                    return 1
                j += 1
        i += 1
    return 0


def ft_lru_gen(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, fi: int,
               fty: str, fv: int) -> int:
    # @lru_cache：按形参逐级 dict 缓存；maxsize/typed 只求值不参与淘汰
    #（stage0 build_lru_wrapper 同口径：缓存无上限）。
    if m.fn_async[fi - 1] == 1 or m.fn_gen[fi - 1] == 1:
        unsup("@lru_cache 不支持生成器/协程")
    meta: list[int] = fn_meta(m, fi)
    if meta[2] == 1 or meta[3] == 1:
        unsup("@lru_cache does not support functions with *args/**kwargs")
    pt: list[str] = m.fn_params[fi - 1]
    ntotal: int = meta[0] + meta[1]
    if ntotal == 0:
        unsup("@lru_cache requires at least one parameter")
    i: int = 0
    while i < ntotal:
        t: str = pt[i]
        ok: int = 0
        if t == "" or t == "unknown" or t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_STR:
            ok = 1
        if ok == 0:
            unsup("@lru_cache parameter has unsupported key type '" + t + "'")
        i += 1
    sig: FtSig = ft_sig_from_fi(m, fi)
    p: int = len(FT_W_KIND)
    fidx: int = ft_wrap_fidx(m)
    hidden: str = "__pa_lru_" + nm + "_" + str(p)
    meta_fi: int = ft_meta_add(m, hidden, sig, n.line, fidx)
    FT_W_KIND.append(2)
    FT_W_IDX.append(fidx)
    FT_W_LABEL.append(hidden)
    FT_W_RET.append(sig.ret)
    FT_W_PT.append(pt)
    FT_W_BOUND.append([])
    FT_W_META.append(meta_fi)
    FT_W_SIG.append(sig)
    FT_W_FTY.append(fty)
    FT_W_LINE.append(n.line)
    root_ty: str = "dict[" + pt[0] + ", unknown]"
    root: int = e_call_rt(m, f, "pa_dict_new", root_ty,
                          [e_const_int(m, f, hash_key_kind_of(pt[0])),
                           e_const_int(m, f, own_kind_of(pt[0])),
                           e_const_int(m, f, 2),
                           e_const_int(m, f, -1), e_const_int(m, f, -1)])
    rc_temp_push_borrowed(m, f, root)
    code: int = fn_def(m, f, IR_INT, "func.code f" + str(fidx))
    ncap: int = e_const_int(m, f, 2)
    cl: int = e_call_rt(m, f, "pa_closure_new", fty, [code, ncap])
    rc_temp_push_borrowed(m, f, cl)
    fcell: int = ft_make_cell(m, f, fv, fty)
    rc_inc(m, f, fcell)
    e_field_set(m, f, cl, 16, fcell)
    ccell: int = ft_make_cell(m, f, root, root_ty)
    rc_inc(m, f, ccell)
    e_field_set(m, f, cl, 24, ccell)
    ft_bind_add(nm, meta_fi)
    return cl


def ft_apply_decorators(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                        fi: int, fty: str) -> None:
    decs: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:10] == "decorator:":
            j: int = 0
            while j < len(n.groups[i].kids):
                decs.append(n.groups[i].kids[j])
                j += 1
        i += 1
    if len(decs) == 0:
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("decorated function global missing: " + nm)
    fv: int = e_load_global(m, f, gi, fty)
    i = len(decs) - 1
    while i >= 0:
        d: Node = decs[i]
        mem: str = ft_dec_member(d)
        if mem == "wraps":
            i -= 1
            continue
        if mem == "lru_cache":
            if d.kind == "CALL":
                args: list[Node] = maybe_grp(d, "args:")
                j = 0
                while j < len(args):
                    gen_expr(m, f, env, args[j])
                    j += 1
                j = 0
                while j < len(d.groups):
                    if d.groups[j].label[0:8] == "keyword ":
                        gen_expr(m, f, env, d.groups[j].kids[0])
                    j += 1
            cl: int = ft_lru_gen(m, f, env, n, nm, fi, fty, fv)
            store_global(m, f, gi, cl)
            fv = cl
            i -= 1
            continue
        unsup("decorator")
        i -= 1


def ft_read_cap(m: IrMod, f: IrFn, cap: int, ty: str) -> int:
    env: int = e_load_slot(m, f, f.env_slot, "unknown")
    cell: int = e_field_get(m, f, env, 16 + 8 * cap, "list[" + ty + "]")
    return e_index_get(m, f, cell, e_const_int(m, f, 0), ty)


def ft_int_in_list(x: int, xs: list[int]) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == x:
            return i
        i += 1
    return -1


def ft_emit_partial(m: IrMod, p: int) -> None:
    sig: FtSig = FT_W_SIG[p]
    orig_pt: list[str] = FT_W_PT[p]
    bound: list[int] = FT_W_BOUND[p]
    fty: str = FT_W_FTY[p]
    rty: str = FT_W_RET[p]
    f: IrFn = IrFn(FT_W_IDX[p], FT_W_LABEL[p], rty)
    f.pnames = sig.pnames
    i: int = 0
    while i < len(sig.param_ty):
        s: int = fn_slot_new(f, sig.param_ty[i])
        f.slot_names[s] = sig.pnames[i]
        f.params.append(s)
        f.param_ty.append(sig.param_ty[i])
        i += 1
    f.param_slots = f.params
    es: int = fn_slot_new(f, "unknown")
    f.slot_names[es] = "__env"
    f.env_slot = es
    f.borrow_slots.append(es)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    m.cur_line = FT_W_LINE[p]
    # 堆形参入口 retain、出口 release（stage0 inc_params/release_slots 同口径）。
    i = 0
    while i < len(f.params):
        if is_heap(f.param_ty[i]):
            lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_inc(m, f, lv)
        i += 1
    callee: int = ft_read_cap(m, f, 0, fty)
    slot_of: list[int] = []
    i = 0
    while i < len(orig_pt):
        slot_of.append(-1)
        i += 1
    rem: int = 0
    i = 0
    while i < len(orig_pt):
        bi: int = ft_int_in_list(i, bound)
        if bi < 0:
            if rem < len(f.params):
                slot_of[i] = f.params[rem]
            rem += 1
        i += 1
    call_args: list[int] = []
    i = 0
    while i < len(orig_pt):
        bi = ft_int_in_list(i, bound)
        if bi >= 0:
            call_args.append(ft_read_cap(m, f, bi + 1, orig_pt[i]))
        else:
            call_args.append(e_load_slot(m, f, slot_of[i], orig_pt[i]))
        i += 1
    res: int = e_call_ind(m, f, callee, rty, call_args)
    if is_heap(rty):
        # 返回值持有的是调用结果那一份引用；直接交给调用方。
        pass
    i = 0
    while i < len(f.params):
        if is_heap(f.param_ty[i]):
            lv2: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_dec(m, f, lv2)
            e_store_slot(m, f, f.params[i], e_const_int(m, f, 0))
        i += 1
    e_return(m, f, res)
    m.funcs.append(f)


def ft_retain_key(m: IrMod, f: IrFn, key: int, kt: str) -> None:
    ok: int = own_kind_of(kt)
    if ok == 1:
        rc_inc(m, f, key)
    elif ok == 2:
        rc_inc_unknown(m, f, key)


def ft_emit_lru(m: IrMod, p: int) -> None:
    sig: FtSig = FT_W_SIG[p]
    pt: list[str] = FT_W_PT[p]
    rty: str = FT_W_RET[p]
    fty: str = FT_W_FTY[p]
    f: IrFn = IrFn(FT_W_IDX[p], FT_W_LABEL[p], rty)
    f.pnames = sig.pnames
    pslots: list[int] = []
    i: int = 0
    while i < len(pt):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = sig.pnames[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        pslots.append(s)
        i += 1
    f.param_slots = f.params
    es: int = fn_slot_new(f, "unknown")
    f.slot_names[es] = "__env"
    f.env_slot = es
    f.borrow_slots.append(es)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    m.cur_line = FT_W_LINE[p]
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    i = 0
    while i < len(f.params):
        if is_heap(f.param_ty[i]):
            lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_inc(m, f, lv)
        i += 1
    callee: int = ft_read_cap(m, f, 0, fty)
    root_ty: str = "dict[" + pt[0] + ", unknown]"
    cur: int = ft_read_cap(m, f, 1, root_ty)
    retslot: int = fn_slot_new(f, rty)
    ntotal: int = len(pt)
    i = 0
    while i < ntotal:
        kt: str = pt[i]
        key: int = e_load_slot(m, f, pslots[i], kt)
        cond: int = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [cur, key])
        hit: int = fn_new_block(f, "lru.hit")
        miss: int = fn_new_block(f, "lru.miss")
        join: int = fn_new_block(f, "lru.join")
        e_branch(m, f, cond, hit, miss)
        if i + 1 < ntotal:
            next_kt: str = pt[i + 1]
            next_ty: str = "dict[" + next_kt + ", unknown]"
            if i + 2 >= ntotal:
                next_ty = "dict[" + next_kt + ", " + rty + "]"
            cs: int = fn_slot_new(f, next_ty)
            fn_switch(f, miss)
            nd: int = e_call_rt(m, f, "pa_dict_new", next_ty,
                                [e_const_int(m, f, hash_key_kind_of(next_kt)),
                                 e_const_int(m, f, own_kind_of(next_kt)),
                                 e_const_int(m, f, 2),
                                 e_const_int(m, f, -1), e_const_int(m, f, -1)])
            rc_temp_push_borrowed(m, f, nd)
            ft_retain_key(m, f, key, kt)
            rc_inc(m, f, nd)
            e_call_rt_void(m, f, "pa_dict_set", [cur, key, nd])
            e_store_slot(m, f, cs, nd)
            e_jump(m, f, join)
            fn_switch(f, hit)
            got: int = e_call_rt(m, f, "pa_dict_get", next_ty, [cur, key])
            e_store_slot(m, f, cs, got)
            e_jump(m, f, join)
            fn_switch(f, join)
            cur = e_load_slot(m, f, cs, next_ty)
        else:
            fn_switch(f, miss)
            call_args: list[int] = []
            j: int = 0
            while j < ntotal:
                call_args.append(e_load_slot(m, f, pslots[j], pt[j]))
                j += 1
            rv: int = e_call_ind(m, f, callee, rty, call_args)
            if is_heap(rty):
                rc_temp_push_borrowed(m, f, rv)
            ft_retain_key(m, f, key, kt)
            if is_heap(rty):
                rc_inc(m, f, rv)
            e_call_rt_void(m, f, "pa_dict_set", [cur, key, rv])
            e_store_slot(m, f, retslot, rv)
            e_jump(m, f, join)
            fn_switch(f, hit)
            got2: int = e_call_rt(m, f, "pa_dict_get", rty, [cur, key])
            e_store_slot(m, f, retslot, got2)
            e_jump(m, f, join)
            fn_switch(f, join)
        i += 1
    outv: int = e_load_slot(m, f, retslot, rty)
    if is_heap(rty):
        rc_inc(m, f, outv)
    rc_cleanup(m, f, mark)
    i = 0
    while i < len(f.params):
        if is_heap(f.param_ty[i]):
            lv2: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_dec(m, f, lv2)
            e_store_slot(m, f, f.params[i], e_const_int(m, f, 0))
        i += 1
    e_return(m, f, outv)
    m.funcs.append(f)


def ft_emit_wrappers(m: IrMod) -> None:
    # 收尾：真实函数全部编译完后，按计划序追加合成包装函数。
    if len(FT_W_KIND) == 0:
        return
    if len(m.funcs) != m.fn_scan_count:
        unsup("synthesized wrapper base mismatch")
    p: int = 0
    while p < len(FT_W_KIND):
        if FT_W_IDX[p] != len(m.funcs):
            unsup("synthesized wrapper index mismatch")
        if FT_W_KIND[p] == 1:
            ft_emit_partial(m, p)
        elif FT_W_KIND[p] == 2:
            ft_emit_lru(m, p)
        else:
            unsup("synthesized wrapper kind")
        p += 1

# ── reduce（stage0 TypeChecker::functools_call + Lowerer::lower_functools）──
def ft_cb_params(ft: str) -> list[str]:
    # 回调签名形参表（不含返回）；非函数值返回空表。
    ps: list[str] = ty_func_parts(ft)
    if len(ps) == 0:
        return ps
    return ps[0:len(ps) - 1]


def ft_cb_fp(ft: str) -> int:
    # 两个形参都必须恰好是 float：回调入口才是 xmm0/xmm1，double 版跳板
    # 才对得上（stage0 同判据；混合 ABI 两套跳板都不对）。
    ps: list[str] = ft_cb_params(ft)
    if len(ps) < 2:
        return 0
    if ps[0] == IR_FLOAT and ps[1] == IR_FLOAT:
        return 1
    return 0
