# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymod.py ——新增段（纯 Python stdlib 源模块编译管线；无语料基线整文件）。
# 顺序契约：lower_base.py → lower_ir.py → lower_import.py → lower_native.py → lower_pymod.py
# （各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── stdlib 源模块（纯 Python 模块）编译管线（B04 剩余大头）──────────────
# 背景：网关把 native 模块成员表做完后，tests/run 语料 B04（import 模块）
# 剩余 72 例的大头是**纯 Python stdlib 源模块**（textwrap/fnmatch/glob/statistics/
# base64/...，见 cpp-final:src/driver/modules.cpp 的 ModuleKind::Python）。stage0 对这类
# 模块的处理是：解析模块源码 -> typecheck 得到模块接口 -> 主单元只登记 import.module
# 与 extern 全局（符号 = pyadamas$<mod>$v$0$g$<member>），模块本体单独编译到 .o。
# canonical 单文件产物（stage0 `asm -O0`）只含**主单元**，因此本管线只需：
#   1) 解析模块源码、机械提取模块接口（顶层 def 的签名/默认值、顶层常量类型、
#      类名），口径 = stage0 typecheck 的 IR 类型文本；
#   2) `import <mod>` 按 stage0 同口径发 import.module（每个模块一次）；
#   3) `<mod>.<member>` 常量 -> load.global（extern 全局，类型来自接口）；
#   4) `<mod>.<member>(...)` -> load.global 函数值 + 间接 call（默认实参按接口
#      默认值在调用点补 const，与 stage0 bind_args 的 -O0 IR 同形）。
# 模块源码可被 pa 自身解析（stdlib/*.py 都是 pa 子集）；接口提取不支持的形态
# 一律 fail-closed 并归因「模块成员表未建模」，不做逐模块特判。
#
# 口径要点（stage0 -O0 实测）：
# * 模块源码路径来自 cpp-final:src/driver/modules.cpp 的模块表（下面的 PYMOD_N/PYMOD_S
#     是由该表机械生成的副本；只收 ModuleKind::Python，NativePython 的扩展源另走
#     原生接口合并，不在本管线）；
#   * 类型文本：object/Any/未知名 -> unknown；裸 list -> list[unknown]；
#     模块内类名原样；函数类型文本带 `=?` 默认值标记、kwonly 前有 `*`；
#   * import.module 的 m 下标 = 模块名在 imports 表中的首次出现序（去重）；
#   * 间接调用的堆返回进临时栈（plain pa_rc_temp，与 lower 的 def_heap 同口径）。
from os.path import exists

def pymod_is_module(nm: str) -> bool:
    i: int = 0
    while i < len(PYMOD_N):
        if PYMOD_N[i] == nm:
            return True
        i += 1
    if PY_CUR_SRCPATH[0] != "":
        if pymod_local_source(PY_CUR_SRCPATH[0], nm) != "":
            return True
    return False


def pymod_basename(p: str) -> str:
    i: int = len(p) - 1
    while i >= 0:
        if p[i] == "/" or p[i] == "\\":
            return p[i + 1:len(p)]
        i -= 1
    return p


def pymod_canon_name(srcpath: str, nm: str) -> str:
    # 相对导入（".mod" / "..pkg.mod"）按当前模块包名展开为规范模块名。
    lv: int = 0
    while lv < len(nm) and nm[lv] == ".":
        lv += 1
    if lv == 0:
        return nm
    cur: str = PY_CUR_MODNAME[0]
    if cur == "" or cur == "__main__":
        return nm
    rest: str = nm[lv:len(nm)]
    parts: list[str] = mod_split(cur, ".")
    base: list[str] = []
    lim: int = len(parts)
    if pymod_basename(srcpath) != "__init__.py":
        lim = lim - 1
    i: int = 0
    while i < lim:
        base.append(parts[i])
        i += 1
    up: int = lv - 1
    while up > 0:
        if len(base) > 0:
            base.pop()
        up -= 1
    if rest != "":
        rp: list[str] = mod_split(rest, ".")
        i = 0
        while i < len(rp):
            if rp[i] != "":
                base.append(rp[i])
            i += 1
    out: str = ""
    i = 0
    while i < len(base):
        if i > 0:
            out += "."
        out += base[i]
        i += 1
    return out


def pymod_local_source(srcpath: str, nm: str) -> str:
    # 本地模块：从源文件目录起逐级向上找 <root>/a/b.py 或 <root>/a/b/__init__.py。
    if nm == "" or nm.find(".") == 0:
        return ""
    parts: list[str] = mod_split(nm, ".")
    rel: str = ""
    i: int = 0
    while i < len(parts):
        if parts[i] == "":
            return ""
        if i > 0:
            rel += "/"
        rel += parts[i]
        i += 1
    d: str = pymod_dirname(srcpath)
    hop: int = 0
    while hop < 10:
        pref: str = ""
        if d != "":
            pref = d + "/"
        c1: str = pref + rel + ".py"
        if pymod_is_file(c1):
            return c1
        c2: str = pref + rel + "/__init__.py"
        if pymod_is_file(c2):
            return c2
        if d == "":
            break
        nd: str = pymod_dirname(d)
        if nd == d:
            break
        d = nd
        hop += 1
    return ""


def pymod_source_rel(nm: str) -> str:
    i: int = 0
    while i < len(PYMOD_N):
        if PYMOD_N[i] == nm:
            return PYMOD_S[i]
        i += 1
    return ""


def pymod_reset() -> None:
    while len(PY_ALIAS_N) > 0:
        PY_ALIAS_N.pop()
        PY_ALIAS_M.pop()
    PY_LOADED.clear()
    while len(PY_STAR_BIND) > 0:
        PY_STAR_BIND.pop()
    while len(PY_VARFN_N) > 0:
        PY_VARFN_N.pop()
        PY_VARFN_K.pop()
    while len(PY_FN_KEY) > 0:
        PY_FN_KEY.pop()
        PY_FN_PARAMS.pop()
        PY_FN_DEFS.pop()
        PY_FN_PNAMES.pop()
        PY_FN_RET.pop()
    while len(PY_CNST_KEY) > 0:
        PY_CNST_KEY.pop()
        PY_CNST_TY.pop()
    PY_CLS_KEY.clear()
    PY_ROOTS.clear()
    while len(PY_RES_M) > 0:
        PY_RES_M.pop()
        PY_RES_N.pop()
    # 模块类管线（lower_pymodcls.py）的类表/方法表/槽表一并清空。
    pymodcls_reset()
    pymod_ann_reset()
    ft_reset()
    while len(PY_FROM_N) > 0:
        PY_FROM_N.pop()
        PY_FROM_MOD.pop()
        PY_FROM_MEM.pop()
        PY_FROM_KIND.pop()
        PY_FROM_TY.pop()


def pymod_alias_add(bind: str, mod: str) -> None:
    i: int = 0
    while i < len(PY_ALIAS_N):
        if PY_ALIAS_N[i] == bind:
            PY_ALIAS_M[i] = mod
            return
        i += 1
    PY_ALIAS_N.append(bind)
    PY_ALIAS_M.append(mod)


def pymod_alias_find(bind: str) -> str:
    i: int = 0
    while i < len(PY_ALIAS_N):
        if PY_ALIAS_N[i] == bind:
            return PY_ALIAS_M[i]
        i += 1
    return ""


# CLI 查接口与编译依赖必须使用同一 stdlib；保留单文件 harness 的仓库布局搜索。
PY_CLI_STDLIB: list[str] = [""]

def pymod_root_candidates(srcpath: str) -> int:
    PY_ROOTS.clear()
    if PY_CLI_STDLIB[0] != "":
        PY_ROOTS.append(PY_CLI_STDLIB[0])
        return 1
    PY_ROOTS.append("stdlib")
    d: str = pymod_dirname(srcpath)
    i: int = 0
    while i < 8:
        if d == "":
            break
        PY_ROOTS.append(d + "/stdlib")
        nd: str = pymod_dirname(d)
        if nd == d:
            break
        d = nd
        i += 1
    return len(PY_ROOTS)


def pymod_dirname(p: str) -> str:
    i: int = len(p) - 1
    while i >= 0:
        if p[i] == "/" or p[i] == "\\":
            return p[0:i]
        i -= 1
    return ""


def pymod_find_source(srcpath: str, nm: str) -> str:
    sp0: str = pymod_local_source(srcpath, nm)
    if sp0 != "":
        return sp0
    rel: str = pymod_source_rel(nm)
    if rel == "":
        return ""
    pymod_root_candidates(srcpath)
    i: int = 0
    while i < len(PY_ROOTS):
        cand: str = PY_ROOTS[i] + "/" + rel
        if pymod_is_file(cand):
            return cand
        i += 1
    return ""


def pymod_is_file(p: str) -> bool:
    # from os.path import exists（native 网关）：不抛异常地判存在。
    if exists(p):
        return True
    return False


# ── 接口提取（模块源码 AST -> 类型文本表）──────────────────────────
def pymod_ann_other_cls(nm: str) -> str:
    # cover1：已加载模块类表里按类名（后缀匹配）找跨模块类注解名；
    # 找不到返回空串（调用方回退 unknown）。
    suffix: str = "." + nm
    i: int = 0
    while i < len(PY_CLS_KEY):
        k: str = PY_CLS_KEY[i]
        if len(k) > len(suffix) and k[len(k) - len(suffix):len(k)] == suffix:
            return nm
        i += 1
    return ""


def pymod_ann_ty(n: Node, mod: str) -> str:
    if n.kind == "LEAF":
        h: str = n.head
        if h == "Name(int)":
            return IR_INT
        if h == "Name(bool)":
            return IR_BOOL
        if h == "Name(str)":
            return IR_STR
        if h == "Name(float)":
            return IR_FLOAT
        if h == "Name(bytes)":
            return "bytes"
        if h == "Name(u64)":
            return "u64"
        if h == "Name(big)":
            return "big"
        if h == "Constant(None)":
            return IR_NONE
        if h.startswith("Name("):
            nm: str = head_args(h)
            # P0：裸容器注解 → 元素域 unknown（stage0 typecheck 的 fresh_hole
            # 在模块接口里的打印口径：list[unknown] / dict[unknown, unknown] / ...）。
            # 此前一律当 unknown 会让 extern 全局类型文本与 stage0 不逐字节。
            if nm == "list":
                return "list[unknown]"
            if nm == "dict":
                return "dict[unknown, unknown]"
            if nm == "tuple":
                return "tuple[unknown]"
            if nm == "set":
                return "set[unknown]"
            key: str = mod + "." + nm
            i: int = 0
            while i < len(PY_CLS_KEY):
                if PY_CLS_KEY[i] == key:
                    return nm
                i += 1
            # cover1：跨模块类名的注解（tarfile 里 `-> BytesIO` 的 io.BytesIO
            # 由模块内 from io import 引入；stage0 typecheck 解析成类名）。
            other: str = pymod_ann_other_cls(nm)
            if other != "":
                return other
            lt: str = pymod_ann_local_ty(nm)
            if lt != "":
                return lt
            if struct_find(nm) >= 0:
                return nm
            at: str = ann_name_ty(nm)
            if at != "":
                return at
            return "unknown"
        if h.startswith("Constant("):
            # cover1：前向引用字符串注解（class 名在函数之后定义时 stage0
            # typecheck 按名字解析）→ 与 Name 注解同口径解析。
            return pymod_ann_const(h, mod)
        return "unknown"
    if n.kind == "BIN" and n.head == "Subscript":
        if n.kids[0].kind != "LEAF":
            return "unknown"
        bh: str = n.kids[0].head
        if bh == "Name(Callable)":
            # typing.Callable[[A, B], R] -> func(A, B) -> R（stage0 typecheck
            # 的模块接口文本；functools.cmp_to_key 的返回函数值）。
            call_args: Node = n.kids[1]
            if call_args.kind != "SEQ" or call_args.head != "Tuple" or len(call_args.kids) != 2:
                return "unknown"
            plist: Node = call_args.kids[0]
            call_fields: list[str] = []
            if plist.kind == "SEQ" and plist.head == "List":
                i0: int = 0
                while i0 < len(plist.kids):
                    call_fields.append(pymod_ann_ty(plist.kids[i0], mod))
                    i0 += 1
            elif plist.kind == "LEAF" and plist.head == "Constant(Ellipsis)":
                call_fields.append("*unknown")
            return ty_func(call_fields, pymod_ann_ty(call_args.kids[1], mod))
        if bh == "Name(Optional)":
            et: str = pymod_ann_ty(n.kids[1], mod)
            if et == "":
                et = "unknown"
            return et + " | None"
        if bh == "Name(list)":
            et: str = pymod_ann_ty(n.kids[1], mod)
            return "list[" + et + "]"
        if bh == "Name(dict)":
            tk: Node = n.kids[1]
            if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
                return "unknown"
            kt: str = pymod_ann_ty(tk.kids[0], mod)
            vt: str = pymod_ann_ty(tk.kids[1], mod)
            return "dict[" + kt + ", " + vt + "]"
        if bh == "Name(deque)" or bh == "Name(Deque)":
            return "collections.deque"
        if bh == "Name(ptr)":
            return "ptr[" + pymod_ann_ty(n.kids[1], mod) + "]"
        if bh == "Name(Chan)":
            return "chan[" + pymod_ann_ty(n.kids[1], mod) + "]"
        if bh == "Name(tuple)":
            tk2: Node = n.kids[1]
            parts: list[Node] = []
            if tk2.kind == "SEQ" and tk2.head == "Tuple":
                parts = tk2.kids
            else:
                parts.append(tk2)
            # tuple[T, ...] 是变长元组，不能退化为固定二元组（单元素 repr 需要尾逗号）。
            if len(parts) == 2 and parts[1].kind == "LEAF" and parts[1].head == "Constant(Ellipsis)":
                return "tuple[" + pymod_ann_ty(parts[0], mod) + ", ...]"
            txt: str = "tuple["
            i2: int = 0
            while i2 < len(parts):
                if i2 > 0:
                    txt += ", "
                txt += pymod_ann_ty(parts[i2], mod)
                i2 += 1
            return txt + "]"
        return "unknown"
    if n.kind == "BIN" and n.head == "BinOp(|)":
        lt: str = pymod_ann_ty(n.kids[0], mod)
        rt: str = pymod_ann_ty(n.kids[1], mod)
        if lt == "" or rt == "":
            return "unknown"
        if rt == IR_NONE:
            return lt + " | None"
        if lt == IR_NONE:
            return rt + " | None"
        return lt + " | " + rt
    if n.kind == "BIN" and n.head[0:11] == "Attribute(.":
        attr: str = n.head[11:len(n.head) - 1]
        if is_name_expr(n.kids[0]):
            bnm: str = head_args(n.kids[0].head)
            at: str = ann_tbl_find(ANN_ATTR_TYS, bnm + "." + attr)
            if at != "":
                return at
        return "unknown"
    return "unknown"


# 默认值编码：i<十进制> / f<十进制文本> / b0|b1 / s<原始串> / n(None) /
# x=有默认值但不可字面化（调用点用默认时 fail-closed）。"" = 无默认值。
# cover1：模块常量名的默认值（tarfile.open(format=PAX_FORMAT)）按模块
# 常量表里登记的字面量编码还原（stage0 在调用点直接内联 const.int 2）。
PY_CUR_MOD: list[str] = []
PY_DEFV_KEY: list[str] = []
PY_DEFV_VAL: list[str] = []


def pymod_defval_add(mod: str, name: str, enc: str) -> None:
    key: str = mod + "." + name
    i: int = 0
    while i < len(PY_DEFV_KEY):
        if PY_DEFV_KEY[i] == key:
            PY_DEFV_VAL[i] = enc
            return
        i += 1
    PY_DEFV_KEY.append(key)
    PY_DEFV_VAL.append(enc)


def pymod_defval_find(mod: str, name: str) -> str:
    key: str = mod + "." + name
    i: int = 0
    while i < len(PY_DEFV_KEY):
        if PY_DEFV_KEY[i] == key:
            return PY_DEFV_VAL[i]
        i += 1
    return ""


def pymod_scan_defvals(mod: str, st: Node) -> None:
    # 模块级「标注/赋值 + 字面量初值」常量：登记默认值可还原的字面量编码。
    tg: Node = st
    vn: list[Node] = []
    if st.kind == "LABELED" and st.head == "AnnAssign":
        tg = grp(st, "target:")[0]
        vals0: list[Node] = maybe_grp(st, "value:")
        if len(vals0) == 1:
            vn.append(vals0[0])
    elif st.kind == "LABELED" and st.head == "Assign":
        vals1: list[Node] = grp(st, "value:")
        if len(vals1) == 1:
            vn.append(vals1[0])
        tg = grp(st, "target:")[0]
    if not vn:
        return
    if not is_name_expr(tg):
        return
    enc: str = pymod_default_enc(vn[0])
    if enc not in ("", "x"):
        pymod_defval_add(mod, head_args(tg.head), enc)


def pymod_default_enc(n: Node) -> str:
    if is_name_expr(n):
        # cover1：默认值是模块常量名（tarfile.open(format=PAX_FORMAT)）：
        # 模块常量表里登记过字面量初值时按同值编码（stage0 在调用点内联常量）。
        if len(PY_CUR_MOD) > 0:
            found: str = pymod_defval_find(PY_CUR_MOD[0], head_args(n.head))
            if found != "":
                return found
        # 非字面量默认值：编码 x = 调用点用默认时 fail-closed（保持「有默认」形状）。
        return "x"
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op == "-" and len(n.kids) == 1:
            e: str = pymod_default_enc(n.kids[0])
            if e.startswith("i"):
                return "i-" + e[1:]
            if e.startswith("B"):
                return "B-" + e[1:]
            if e.startswith("f"):
                return "f-" + e[1:]
        return "x"
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return "x"
    if node_has_label(n, "float"):
        # parser dump 的 float 文本是 .6g（1.0 会退化成 Constant(1)）：默认值按
        # 源码原文编码，交给 float() 还原（stage0 LiteralValue::Float 同口径）。
        return "f" + n.ftext
    inner: str = const_inner(n.head)
    if inner == "None":
        return "n"
    if inner == "True":
        return "b1"
    if inner == "False":
        return "b0"
    if inner.startswith("big "):
        return "B" + inner[4:len(inner)]
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        # bytes 默认值：stage0 LiteralValue::Kind::Bytes（IR const.bytes）。
        return "y" + decode_bytes_inner(inner[2:len(inner) - 1])
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        if len(inner) < 2:
            return "x"
        return "s" + decode_str_inner(inner[1:len(inner) - 1])
    if inner.find(".") >= 0 or inner.find("e") >= 0 or inner.find("E") >= 0:
        return "f" + inner
    if len(inner) > 3 and inner.endswith("u64"):
        return "u" + inner
    return "i" + inner


def pymod_default_ty(enc: str) -> str:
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
    if c == "n":
        return IR_NONE
    if c == "y":
        return "bytes"
    if c == "u":
        return "u64"
    if c == "B":
        return "big"
    return ""


def pymod_ftype(params: list[str], defs: list[str], ret: str) -> str:
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        if params[i] == "*":
            s += "*"
        elif params[i][0:1] == "*":
            # B03：*args 形参（接口表项编码 "*<元素类型>"）→ "*<ty>"。
            s += params[i]
        else:
            s += params[i]
            if i < len(defs):
                if defs[i] != "":
                    s += "=?"
        i += 1
    s += ") -> " + ret
    return s


def pymod_add_fn(mod: str, name: str, params: list[str], defs: list[str], pnames: list[str], ret: str) -> None:
    PY_FN_KEY.append(mod + "." + name)
    PY_FN_PARAMS.append(params)
    PY_FN_DEFS.append(defs)
    PY_FN_PNAMES.append(pnames)
    PY_FN_RET.append(ret)


def pymod_add_const(mod: str, name: str, ty: str) -> None:
    PY_CNST_KEY.append(mod + "." + name)
    PY_CNST_TY.append(ty)


def pymod_add_cls(mod: str, name: str) -> None:
    PY_CLS_KEY.append(mod + "." + name)


def pymod_scan_fn(mod: str, n: Node, ret: str) -> None:
    # 顶层函数接口：posonly/arg + kwonly（kwonly 前插 "*"）；vararg/kwarg/
    # 无返回注解的形态不建模（成员查询时 fail-closed）。
    params: list[str] = []
    defs: list[str] = []
    pnames: list[str] = []
    tail_defaults: list[Node] = n.defaults
    ndef: int = len(tail_defaults)
    npos: int = 0
    i: int = 0
    while i < len(n.args_info):
        a0: ArgRec = n.args_info[i]
        if a0.kind == "arg" or a0.kind == "posonly":
            npos += 1
        i += 1
    kidx: int = 0
    started_kw: bool = False
    has_va: bool = False
    i = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        k: str = a.kind
        if k == "kwarg":
            return
        pty: str = "unknown"
        if a.ann.kind != "":
            pty = pymod_ann_ty(a.ann, mod)
        if k == "vararg":
            # B03（heapq.merge）：*args 建模为形参表项 "*<元素类型>"；
            # 调用点把它打包成 list[<元素类型>]（stage0 bind_args 口径）。
            params.append("*" + pty)
            defs.append("")
            pnames.append(a.name)
            has_va = True
            i += 1
            continue
        if k == "kwonly":
            if not started_kw and not has_va:
                params.append("*")
                defs.append("")
                pnames.append("")
                started_kw = True
            params.append(pty)
            pnames.append(a.name)
            denc: str = ""
            if kidx < len(n.kw_defaults):
                denc = pymod_default_enc(n.kw_defaults[kidx])
            defs.append(denc)
            kidx += 1
        else:
            params.append(pty)
            pnames.append(a.name)
            # 尾部默认值按位置对齐：npos 个位置参数的最后 ndef 个有默认。
            denc2: str = ""
            if i >= npos - ndef:
                di: int = i - (npos - ndef)
                if di >= 0 and di < ndef:
                    denc2 = pymod_default_enc(tail_defaults[di])
            defs.append(denc2)
        i += 1
    # contextlib.contextmanager 的返回类型是**合成包装函数**类型（stage0
    # cpp-final:src/typecheck/call_modules_cm.cpp 的 contextmanager_func_type 特判，stdlib 源
    # 上无返回注解）：(*args: unknown) -> _GeneratorContextManager。登记这个真实
    # 返回类型，装饰器应用点才能把重绑定后的名字按 *args ABI 调用。
    fnm: str = head_args(n.head)
    if ret == "" and mod == "contextlib" and fnm == "contextmanager":
        ret = "func(*unknown) -> _GeneratorContextManager"
    if ret == "":
        # 未注解返回：导出接口先按 unknown 建模（跨模块调用仍可走统一 ABI），
        # 具体类型由后续推断收敛；缺失登记会让 from-import 直接拒编。
        ret = "unknown"
    pymod_add_fn(mod, fnm, params, defs, pnames, ret)


def pymod_scan_const(mod: str, n: Node) -> None:
    # 顶层常量：AnnAssign 形态按注解；Assign 形态按字面量类型（str/int/float/
    # bool/None；简单同类型 + 拼接由类型相等覆盖）。
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg: Node = grp(n, "target:")[0]
        if not is_name_expr(tg):
            return
        ty: str = pymod_ann_ty(grp(n, "annotation:")[0], mod)
        pymod_add_const(mod, head_args(tg.head), ty)
        return
    if n.kind != "LABELED" or n.head != "Assign":
        return
    vals: list[Node] = grp(n, "value:")
    if len(vals) != 1:
        return
    ty2: str = pymod_const_ty(mod, vals[0])
    if ty2 == "":
        return
    j: int = 0
    while j < len(n.groups):
        if n.groups[j].label == "target:":
            tg2: Node = n.groups[j].kids[0]
            if is_name_expr(tg2):
                pymod_add_const(mod, head_args(tg2.head), ty2)
        j += 1


def pymod_const_ty(mod: str, n: Node) -> str:
    e: str = pymod_default_enc(n)
    if e not in ("", "x"):
        return pymod_default_ty(e)
    # dict 字面量常量（errno.errorcode = {...}）：模块级 dict 的键/值域
    # 由字面量逐项 join 得出（stage0 typecheck 的 dict 字面量定型同口径）。
    # 只有「键域与值域都确定」的 dict 才登记为模块常量 —— 键域含 unknown
    # 时 dict 是待填的洞（stage0 refine_empty_globals），不能当常量导出。
    if n.kind == "LABELED" and n.head == "Dict":
        return pymod_dict_const_ty(n)
    if n.kind == "SEQ" and n.head == "Tuple":
        # 元组常量（functools.WRAPPER_ASSIGNMENTS/UPDATES）。
        txt: str = "tuple["
        i: int = 0
        while i < len(n.kids):
            t: str = pymod_literal_elem_ty(n.kids[i])
            if t == "":
                return ""
            if i > 0:
                txt += ", "
            txt += t
            i += 1
        if len(n.kids) == 0:
            return "tuple[]"
        return txt + "]"
    if is_name_expr(n):
        key: str = mod + "." + head_args(n.head)
        i: int = 0
        while i < len(PY_CNST_KEY):
            if PY_CNST_KEY[i] == key:
                return PY_CNST_TY[i]
            i += 1
        return ""
    if n.kind == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        if op != "+":
            return ""
        lt: str = pymod_const_ty(mod, n.kids[0])
        rt: str = pymod_const_ty(mod, n.kids[1])
        if lt == rt and lt != "":
            return lt
        return ""
    return ""


def pymod_reexport_scan(mod: str, stmts: list[Node], srcpath: str) -> None:
    # 本地模块/包：顶层 from-import 的名字也属于本模块接口（package __init__
    # 的再导出；导出名为绑定名，源成员名单独解析）。
    if pymod_source_rel(mod) != "":
        return
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
            raw: str = st.head[11:len(st.head) - 1]
            tgt: str = pymod_canon_name(srcpath, raw)
            if tgt != mod and pymod_ensure(srcpath, tgt):
                j: int = 0
                while j < len(st.labels):
                    mem: str = st.labels[j]
                    bd: str = mem
                    if j < len(st.imp_names):
                        bd = st.imp_names[j]
                    if mem == "*":
                        j += 1
                        continue
                    fi: int = pymod_fn_row(tgt, mem)
                    if fi >= 0:
                        if pymod_fn_row(mod, bd) < 0:
                            pymod_add_fn(mod, bd, PY_FN_PARAMS[fi][:],
                                         PY_FN_DEFS[fi][:], PY_FN_PNAMES[fi][:],
                                         PY_FN_RET[fi])
                    else:
                        ci: int = pymod_const_idx(tgt, mem)
                        if ci >= 0:
                            if pymod_const_idx(mod, bd) < 0:
                                pymod_add_const(mod, bd, PY_CNST_TY[ci])
                    j += 1
        i += 1


def pymod_public_members(mod: str) -> list[str]:
    out: list[str] = []
    pref: str = mod + "."
    i: int = 0
    while i < len(PY_CNST_KEY):
        k: str = PY_CNST_KEY[i]
        if k[0:len(pref)] == pref:
            nm: str = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    i = 0
    while i < len(PY_FN_KEY):
        k = PY_FN_KEY[i]
        if k[0:len(pref)] == pref:
            nm = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    i = 0
    while i < len(PY_CLS_KEY):
        k = PY_CLS_KEY[i]
        if k[0:len(pref)] == pref:
            nm = k[len(pref):len(k)]
            if nm[0:1] != "_":
                if pymod_not_in(out, nm):
                    out.append(nm)
        i += 1
    return out


def pymod_not_in(xs: list[str], nm: str) -> bool:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            return False
        i += 1
    return True


def pymod_yenv_set(ns: list[str], ts: list[str], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            ts[i] = ty
            return
        i += 1
    ns.append(nm)
    ts.append(ty)


def pymod_yenv_get(ns: list[str], ts: list[str], nm: str) -> str:
    i: int = 0
    while i < len(ns):
        if ns[i] == nm:
            return ts[i]
        i += 1
    return "unknown"


def pymod_yield_expr_ty(n: Node, ns: list[str], ts: list[str]) -> str:
    if n.kind == "LEAF":
        e: str = pymod_default_enc(n)
        if e not in ("", "x"):
            return pymod_default_ty(e)
        if n.head[0:9] == "Constant(":
            inner: str = const_inner(n.head)
            if inner.startswith("big "):
                return "big"
        return "unknown"
    if is_name_expr(n):
        return pymod_yenv_get(ns, ts, head_args(n.head))
    if n.kind == "BIN":
        if is_attribute_expr(n):
            return "unknown"
        if n.head[0:6] == "BinOp(":
            op: str = head_args(n.head)
            lt: str = pymod_yield_expr_ty(n.kids[0], ns, ts)
            rt: str = pymod_yield_expr_ty(n.kids[1], ns, ts)
            if op == "+":
                if lt == IR_STR and rt == IR_STR:
                    return IR_STR
                if lt == IR_STR or rt == IR_STR:
                    if (lt == IR_STR and (rt == IR_INT or rt == IR_BOOL)) or (rt == IR_STR and (lt == IR_INT or lt == IR_BOOL)):
                        return IR_STR
                    return "unknown"
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if lt == IR_INT or lt == IR_BOOL:
                    if rt == IR_INT or rt == IR_BOOL:
                        return IR_INT
                return "unknown"
            if op == "*":
                if lt == IR_STR and (rt == IR_INT or rt == IR_BOOL):
                    return IR_STR
                if rt == IR_STR and (lt == IR_INT or lt == IR_BOOL):
                    return IR_STR
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if (lt == IR_INT or lt == IR_BOOL) and (rt == IR_INT or rt == IR_BOOL):
                    return IR_INT
                return "unknown"
            if op in ("-", "//", "%", "**", "&", "|", "^", "<<", ">>"):
                if lt == IR_FLOAT or rt == IR_FLOAT:
                    return IR_FLOAT
                if (lt == IR_INT or lt == IR_BOOL) and (rt == IR_INT or rt == IR_BOOL):
                    return IR_INT
                return "unknown"
            return "unknown"
        if n.head[0:7] == "UnaryOp":
            op = head_args(n.head)
            if op == "not":
                return IR_BOOL
            ut: str = pymod_yield_expr_ty(n.kids[0], ns, ts)
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == IR_FLOAT or ut == "big":
                return ut
            return "unknown"
        if n.head[0:5] == "Compare" or n.head[0:6] == "BoolOp":
            return IR_BOOL
        if n.head[0:8] == "Subscript":
            bt: str = pymod_yield_expr_ty(n.kids[0], ns, ts)
            if bt == IR_STR:
                return IR_STR
            return "unknown"
    if n.kind == "SEQ" and n.head == "Tuple":
        return "tuple[unknown]"
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            fe: Node = fk[0]
            if is_name_expr(fe):
                cnm: str = head_args(fe.head)
                if cnm == "str" or cnm == "repr" or cnm == "chr":
                    return IR_STR
                if cnm == "int" or cnm == "ord" or cnm == "len" or cnm == "hash":
                    return IR_INT
                if cnm == "float":
                    return IR_FLOAT
                if cnm == "bool":
                    return IR_BOOL
                if cnm == "list" or cnm == "sorted":
                    return "list[unknown]"
                return "unknown"
            if is_attribute_expr(fe):
                mem: str = fe.head[11:len(fe.head) - 1]
                rt0: str = pymod_yield_expr_ty(fe.kids[0], ns, ts)
                if rt0 == IR_STR and mem in ("upper", "lower", "strip", "lstrip", "rstrip", "replace", "join", "title", "capitalize"):
                    return IR_STR
                if mem in ("append", "extend"):
                    return IR_NONE
            return "unknown"
    return "unknown"


def pymod_guess_iter_ty(n: Node, ns: list[str], ts: list[str]) -> str:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]) and head_args(fk[0].head) == "range":
            return IR_INT
    t: str = pymod_yield_expr_ty(n, ns, ts)
    if t.startswith("list[") and t[len(t) - 1:len(t)] == "]":
        return t[5:len(t) - 1]
    if t.startswith("generator[") and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    if t == IR_STR:
        return IR_STR
    return "unknown"


def pymod_scan_yields(n: Node, ns: list[str], ts: list[str], out: list[str]) -> None:
    if n.kind == "BIN" and n.head == "Yield":
        if len(n.kids) > 0:
            out.append(pymod_yield_expr_ty(n.kids[0], ns, ts))
        else:
            out.append(IR_NONE)
        if len(n.kids) > 0:
            pymod_scan_yields(n.kids[0], ns, ts, out)
        return
    if n.kind == "BIN" and n.head == "YieldFrom":
        if len(n.kids) > 0:
            out.append(pymod_guess_iter_ty(n.kids[0], ns, ts))
            pymod_scan_yields(n.kids[0], ns, ts, out)
        return
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return
    if n.kind == "FOR":
        tg: list[Node] = grp(n, "target:")
        it: list[Node] = grp(n, "iter:")
        if len(it) > 0:
            pymod_scan_yields(it[0], ns, ts, out)
        added: bool = False
        if len(tg) > 0 and is_name_expr(tg[0]) and len(it) > 0:
            nm: str = head_args(tg[0].head)
            pymod_yenv_set(ns, ts, nm, pymod_guess_iter_ty(it[0], ns, ts))
            added = True
        bs: list[Node] = grp(n, "body:")
        j: int = 0
        while j < len(bs):
            pymod_scan_yields(bs[j], ns, ts, out)
            j += 1
        os: list[Node] = maybe_grp(n, "orelse:")
        j = 0
        while j < len(os):
            pymod_scan_yields(os[j], ns, ts, out)
            j += 1
        return
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg2: list[Node] = grp(n, "target:")
        an: list[Node] = grp(n, "annotation:")
        if len(tg2) > 0 and len(an) > 0 and is_name_expr(tg2[0]):
            pymod_yenv_set(ns, ts, head_args(tg2[0].head), pymod_ann_ty(an[0], PY_CUR_MOD[0]))
    i: int = 0
    while i < len(n.kids):
        pymod_scan_yields(n.kids[i], ns, ts, out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        k: int = 0
        while k < len(n.groups[j].kids):
            pymod_scan_yields(n.groups[j].kids[k], ns, ts, out)
            k += 1
        j += 1


def pymod_gen_elem_ty(st: Node, mod: str) -> str:
    ns: list[str] = []
    ts: list[str] = []
    i: int = 0
    while i < len(st.args_info):
        a: ArgRec = st.args_info[i]
        pty: str = "unknown"
        if a.ann.kind != "":
            pty = pymod_ann_ty(a.ann, mod)
        if a.kind == "arg" or a.kind == "posonly" or a.kind == "kwonly":
            pymod_yenv_set(ns, ts, a.name, pty)
        i += 1
    ys: list[str] = []
    body: list[Node] = grp(st, "body:")
    i = 0
    while i < len(body):
        pymod_scan_yields(body[i], ns, ts, ys)
        i += 1
    acc: str = ""
    i = 0
    while i < len(ys):
        t: str = ys[i]
        if acc == "":
            acc = t
        elif acc != t:
            return "unknown"
        i += 1
    if acc == "":
        return "unknown"
    return acc


def pymod_is_cm_decorated(stmts: list[Node], fn: Node) -> int:
    # @contextmanager（来自本模块 from contextlib import contextmanager /
    # import contextlib）：导出的名字是 (*args: unknown) -> _GeneratorContextManager。
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) != 1:
        return 0
    d: Node = ds[0]
    if is_name_expr(d):
        dn: str = head_args(d.head)
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
                raw: str = st.head[11:len(st.head) - 1]
                tgt: str = pymod_canon_name(PY_CUR_SRCPATH[0], raw)
                if tgt == "contextlib":
                    j: int = 0
                    while j < len(st.labels):
                        mem: str = st.labels[j]
                        bd: str = mem
                        if j < len(st.imp_names):
                            bd = st.imp_names[j]
                        if bd == dn and mem == "contextmanager":
                            return 1
                        j += 1
            i += 1
        return 0
    if is_attribute_expr(d):
        if d.head[11:len(d.head) - 1] == "contextmanager" and is_name_expr(d.kids[0]):
            if pymodcls_import_mod_of(stmts, head_args(d.kids[0].head)) == "contextlib":
                return 1
    return 0


def pymod_extract(mod: str, stmts: list[Node], srcpath: str) -> None:
    pymod_ann_scope_push(srcpath, stmts)
    # 模块 struct 布局登记到当前编译单元布局表（字段类型/偏移跨模块可见）。
    struct_prescan_stmts(stmts)
    # 先登记类名（注解解析用）与常量字面量默认值表，再提取函数/常量。
    PY_CUR_MOD.clear()
    PY_CUR_MOD.append(mod)
    if pymod_const_idx(mod, "__name__") < 0:
        pymod_add_const(mod, "__name__", IR_STR)
    if pymod_const_idx(mod, "__file__") < 0:
        pymod_add_const(mod, "__file__", IR_STR)
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "CLASSDEF":
            pymod_add_cls(mod, head_args(st.head))
        else:
            pymod_scan_defvals(mod, st)
        i += 1
    # 模块类布局/方法表（构造签名 + vcall 槽号 + 属性/异常类）。
    pymodcls_scan(mod, stmts)
    pymod_reexport_scan(mod, stmts, srcpath)
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "FUNCDEF":
            ret: str = ""
            if pymod_is_cm_decorated(stmts, st) == 1:
                pymod_add_fn(mod, head_args(st.head), ["*unknown"], [""],
                             ["args"], "_GeneratorContextManager")
                i += 1
                continue
            rg: list[Node] = maybe_grp(st, "returns:")
            if rg:
                ret = pymod_ann_ty(rg[0], mod)
            body_f: list[Node] = grp(st, "body:")
            has_y: int = cov_has_yield_block(body_f)
            is_async_f: bool = st.head.find(" async") >= 0
            if has_y == 1:
                yty: str = pymod_gen_elem_ty(st, mod)
                if is_async_f:
                    if not ret.startswith("asyncgen["):
                        ret = "asyncgen[" + yty + "]"
                else:
                    if not ret.startswith("generator[") and ret != "generator":
                        ret = "generator[" + yty + "]"
            elif is_async_f:
                if ret == "":
                    ret = IR_NONE
                if not ret.startswith("coroutine["):
                    ret = "coroutine[" + ret + "]"
            # contextlib.contextmanager 无返回注解，但 stage0 的
            # contextmanager_func_type 把装饰后的名字定型为
            # (*args: unknown) -> _GeneratorContextManager；接口表登记同一类型，
            # 装饰器应用点与调用点才能按 *args 包装 ABI 降级。
            if ret == "" and mod == "contextlib" and head_args(st.head) == "contextmanager":
                ret = "func(*unknown) -> _GeneratorContextManager"
            pymod_scan_fn(mod, st, ret)
        elif st.kind == "LABELED":
            pymod_scan_const(mod, st)
        i += 1
    pymod_ann_scope_pop()


def pymod_ensure(srcpath: str, mod: str) -> bool:
    if mod == "typing": typing_seed()  # B02：typing 合成接口表
    i: int = 0
    while i < len(PY_LOADED):
        if PY_LOADED[i] == mod:
            return True
        i += 1
    sp: str = pymod_find_source(srcpath, mod)
    if sp == "":
        return False
    src: str = read_source(sp)
    tree: Node = parse_source(src)
    if tree.kind != "SEQ" or tree.head != "Module":
        return False
    # 模块接口提取需与本地编译同口径：@dataclass 在提取前展开合成
    # __init__/__repr__/__eq__，否则跨模块构造/方法签名缺失。
    expand_dc_list(tree.kids, "")
    PY_LOADED.append(mod)
    sv_src: str = PY_CUR_SRCPATH[0]
    sv_mod: str = PY_CUR_MODNAME[0]
    PY_CUR_SRCPATH[0] = sp
    PY_CUR_MODNAME[0] = mod
    pymod_extract(mod, tree.kids, sp)
    PY_CUR_SRCPATH[0] = sv_src
    PY_CUR_MODNAME[0] = sv_mod
    return True


# ── 成员查询 ───────────────────────────────────────────────────────
def pymod_fn_row(mod: str, member: str) -> int:
    key: str = mod + "." + member
    i: int = 0
    while i < len(PY_FN_KEY):
        if PY_FN_KEY[i] == key:
            return i
        i += 1
    return -1


def pymod_var_fn_add(nm: str, mod: str, mem: str) -> None:
    key: str = mod + "." + mem
    i: int = 0
    while i < len(PY_VARFN_N):
        if PY_VARFN_N[i] == nm:
            PY_VARFN_K[i] = key
            return
        i += 1
    PY_VARFN_N.append(nm)
    PY_VARFN_K.append(key)


def pymod_var_fn_row(nm: str) -> int:
    i: int = 0
    while i < len(PY_VARFN_N):
        if PY_VARFN_N[i] == nm:
            k: int = 0
            while k < len(PY_FN_KEY):
                if PY_FN_KEY[k] == PY_VARFN_K[i]:
                    return k
                k += 1
            return -1
        i += 1
    return -1


def pymod_const_idx(mod: str, member: str) -> int:
    key: str = mod + "." + member
    i: int = 0
    while i < len(PY_CNST_KEY):
        if PY_CNST_KEY[i] == key:
            return i
        i += 1
    return -1


def pymod_is_cls(mod: str, member: str) -> int:
    key: str = mod + "." + member
    i: int = 0
    while i < len(PY_CLS_KEY):
        if PY_CLS_KEY[i] == key:
            return 1
        i += 1
    return 0


# Symbol numbers in emitted instructions are local to this module.
def lower_symbol_index(table: list[str], key: str) -> int:
    for i, item in enumerate(table):
        if item == key:
            return i
    table.append(key)
    return len(table) - 1


def pymod_emit_import(m: IrMod, f: IrFn, mod: str) -> None:
    idx: int = lower_symbol_index(m.facts.imports, mod)
    fn_emit(m, f, "import.module", "import.module m" + str(idx))


# ── 导入语句 / 成员解析 / 降级 ─────────────────────────────────────
def pymod_parse_import_head(h: str) -> int:
    # "Import a as b, c" -> PY_ITEM_N/PY_ITEM_B。
    while len(PY_ITEM_N) > 0:
        PY_ITEM_N.pop()
        PY_ITEM_B.pop()
    toks: list[str] = mod_split(h[7:].replace(",", " "), " ")
    items: list[str] = []
    i0: int = 0
    while i0 < len(toks):
        if toks[i0] != "":
            items.append(toks[i0])
        i0 += 1
    i: int = 0
    while i < len(items):
        mname: str = items[i]
        bind: str = mname
        if i + 2 < len(items):
            if items[i + 1] == "as":
                bind = items[i + 2]
                i += 2
        PY_ITEM_N.append(mname)
        PY_ITEM_B.append(bind)
        i += 1
    return len(PY_ITEM_N)


def pymod_gen_import(m: IrMod, f: IrFn, n: Node) -> bool:
    # 纯 Python 模块 import：登记别名 + 发 import.module；全 native 时返回 0
    # 交回的 mod_import_items 路径。
    cnt: int = pymod_parse_import_head(n.head)
    if cnt == 0:
        return False
    i: int = 0
    while i < cnt:
        PY_ITEM_N[i] = pymod_canon_name(m.srcpath, PY_ITEM_N[i])
        i += 1
    any_py: bool = False
    i = 0
    while i < cnt:
        if pymod_is_module(PY_ITEM_N[i]):
            any_py = True
        i += 1
    if not any_py:
        return False
    i = 0
    while i < cnt:
        if not pymod_is_module(PY_ITEM_N[i]):
            unsup("import " + PY_ITEM_N[i] + " (混合 native/纯 Python 模块导入未建模)")
        i += 1
    i = 0
    while i < cnt:
        mname: str = PY_ITEM_N[i]
        bind: str = PY_ITEM_B[i]
        if mname.find(".") >= 0 and bind == mname:
            unsup("import " + mname + " (请使用 as 别名)")
        if not pymod_ensure(m.srcpath, mname):
            unsup("import " + mname + " (模块源未找到/接口提取失败)")
        pymod_alias_add(bind, mname)
        pymod_emit_import(m, f, mname)
        i += 1
    return True


def pymod_has_member(mod: str, nm: str) -> bool:
    if pymod_fn_row(mod, nm) >= 0:
        return True
    if pymod_const_idx(mod, nm) >= 0:
        return True
    if pymodcls_of_attr(mod, nm) >= 0:
        return True
    return False


def pymod_star_register(mod: str) -> None:
    pubs: list[str] = pymod_public_members(mod)
    i: int = 0
    while i < len(pubs):
        nm: str = pubs[i]
        pymod_from_register_bind(mod, nm, nm)
        if pymod_not_in(PY_STAR_BIND, nm):
            PY_STAR_BIND.append(nm)
        i += 1


def pymod_scan_imports(stmts: list[Node], srcpath: str) -> None:
    # 模块级 import 预处理：只登记纯 Python 模块别名（与 mod_scan_imports 同
    # 口径，错误留给 gen_stmt 按语句顺序出）。接口必须在这里**预加载**：全局
    # 类型推断（infer_module_globals）早于语句降级，那时成员查询已经需要接口表。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Import ":
            cnt: int = pymod_parse_import_head(st.head)
            j: int = 0
            while j < cnt:
                mn: str = pymod_canon_name(srcpath, PY_ITEM_N[j])
                if pymod_is_module(mn):
                    if pymod_ensure(srcpath, mn):
                        pymod_alias_add(PY_ITEM_B[j], mn)
                j += 1
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # from-import 纯 Python 模块成员登记（全局槽类型 = 成员类型；
            # 函数/常量绑定初始化与类别名见 pymod_fromimport）。
            modf: str = st.head[11:len(st.head) - 1]
            modf = pymod_canon_name(srcpath, modf)
            if pymod_is_module(modf):
                if pymod_ensure(srcpath, modf):
                    jf: int = 0
                    while jf < len(st.labels):
                        mem: str = st.labels[jf]
                        bd: str = mem
                        if jf < len(st.imp_names):
                            bd = st.imp_names[jf]
                        if mem == "*":
                            pymod_star_register(modf)
                        elif pymod_has_member(modf, mem):
                            pymod_from_register_bind(modf, bd, mem)
                        else:
                            sub: str = modf + "." + mem
                            if pymod_is_module(sub):
                                if pymod_ensure(srcpath, sub):
                                    pymod_alias_add(bd, sub)
                            else:
                                pymod_from_register_bind(modf, bd, mem)
                        jf += 1
        elif k in ("IF", "WHILE", "FOR"):
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if lab in ("body:", "orelse:"):
                    pymod_scan_imports(st.groups[j2].kids, srcpath)
                j2 += 1
        i += 1


def pymod_node_module(n: Node) -> str:
    if is_name_expr(n):
        return pymod_alias_find(head_args(n.head))
    return ""


def pymod_attr_resolve(n: Node) -> int:
    # 返回：0=不是纯 Python 模块成员；1=函数；2=常量；3=模块已识别但成员未建模。
    if not is_attribute_expr(n):
        return 0
    mod: str = pymod_node_module(n.kids[0])
    if mod == "":
        return 0
    while len(PY_RES_M) > 0:
        PY_RES_M.pop()
        PY_RES_N.pop()
    member: str = n.head[11:len(n.head) - 1]
    PY_RES_M.append(mod)
    PY_RES_N.append(member)
    # T-COV B04：itertools 原生成员（rt 直调，lower_itertools）。
    if mod == "itertools" and it_native_member(member):
        return 5
    # functools 原生成员（reduce/wraps/partial/lru_cache）。
    if mod == "functools" and ft_native_member(member):
        return 5
    if pymod_fn_row(mod, member) >= 0:
        return 1
    if pymod_const_idx(mod, member) >= 0:
        return 2
    # 模块类（构造/方法/属性/异常类，lower_pymodcls.py）。
    if pymodcls_of_attr(mod, member) >= 0:
        return 4
    return 3


def pymod_member_ty_text(mod: str, member: str) -> str:
    fi: int = pymod_fn_row(mod, member)
    if fi >= 0:
        return pymod_ftype(PY_FN_PARAMS[fi], PY_FN_DEFS[fi], PY_FN_RET[fi])
    ci: int = pymod_const_idx(mod, member)
    if ci >= 0:
        return PY_CNST_TY[ci]
    return ""


def pymod_special_result(m: IrMod, env: Env, n: Node, mod: str, member: str, ret: str) -> str:
    # Standard library copy hooks preserve the outer type, not the alias.
    if mod == "copy" and (member in ("copy", "deepcopy")) and ret == "unknown":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 1 and call_has_keywords(n) == 0:
            ty: str = expr_type(m, env, args[0])
            if ty == IR_STR or ty == IR_INT or ty_is_list_ty(ty) == 1:
                return ty
            if ty_is_dict_ty(ty) or ty_is_set_ty(ty):
                return ty
    return ret


def pymod_ret_ty_text(mod: str, member: str) -> str:
    fi: int = pymod_fn_row(mod, member)
    if fi >= 0:
        return PY_FN_RET[fi]
    return ""
# ── from-import 纯 Python 模块成员──────────────────────────────
# stage0 口径（from csv import reader, writer）：
#   * 绑定名占模块级全局槽（hoist_globals）：函数 = func(...) 文本、常量 =
#     常量类型、类 = 类名；
#   * 函数/常量绑定在 import 语句处初始化：extern 全局 load → 绑定槽 store
#     （函数：新值 rc_inc + 旧值 rc_dec；常量：纯 load+store，无 RC）；
#   * 类绑定是编译期别名（import 语句处无 IR；构造调用点发射 extern ctor
#     符号 + 间接 call，与 mod.Cls(...) 同形）。
def pymod_from_row(nm: str) -> int:
    i: int = 0
    while i < len(PY_FROM_N):
        if PY_FROM_N[i] == nm:
            return i
        i += 1
    return -1

def pymod_from_ty(nm: str) -> str:
    r: int = pymod_from_row(nm)
    if r < 0:
        return ""
    return PY_FROM_TY[r]


def pymod_from_ret(nm: str) -> str:
    # 绑定名作为被调用者的结果类型：函数 = 返回类型；常量 = 常量类型；
    # 类 = 类名（构造结果）。
    r: int = pymod_from_row(nm)
    if r < 0:
        return ""
    if PY_FROM_KIND[r] == 1:
        fi: int = pymod_fn_row(PY_FROM_MOD[r], PY_FROM_MEM[r])
        if fi < 0:
            return ""
        return PY_FN_RET[fi]
    if PY_FROM_KIND[r] == 3:
        return PY_FROM_MEM[r]
    return PY_FROM_TY[r]


def pymod_from_add(nm: str, mod: str, member: str, kind: int, ty: str) -> None:
    i: int = 0
    while i < len(PY_FROM_N):
        if PY_FROM_N[i] == nm:
            PY_FROM_MOD[i] = mod
            PY_FROM_MEM[i] = member
            PY_FROM_KIND[i] = kind
            PY_FROM_TY[i] = ty
            return
        i += 1
    PY_FROM_N.append(nm)
    PY_FROM_MOD.append(mod)
    PY_FROM_MEM.append(member)
    PY_FROM_KIND.append(kind)
    PY_FROM_TY.append(ty)


def pymod_from_register_bind(mod: str, bind: str, nm: str) -> None:
    # 成员类型：函数（已建模签名/返回）> 常量 > 类（含异常类）。未建模成员
    # 不登记，由 gen_stmt 在语句顺序处 fail-closed（保持首错口径）。
    # T-COV B04：itertools 原生成员从-导入（kind 4 = 无 import 语句 IR）。
    if mod == "itertools" and it_native_member(nm):
        pymod_from_add(bind, mod, nm, 4, it_glob_ty(nm))
        it_imp_add(bind, nm)
        return
    # functools 原生成员从-导入（kind 4，同 itertools 口径）。
    if mod == "functools" and ft_native_member(nm):
        pymod_from_add(bind, mod, nm, 4, ft_glob_ty(nm))
        ft_imp_add(bind, nm)
        return
    fi: int = pymod_fn_row(mod, nm)
    if fi >= 0:
        pymod_from_add(bind, mod, nm, 1,
                       pymod_ftype(PY_FN_PARAMS[fi], PY_FN_DEFS[fi], PY_FN_RET[fi]))
        return
    ci: int = pymod_const_idx(mod, nm)
    if ci >= 0:
        pymod_from_add(bind, mod, nm, 2, PY_CNST_TY[ci])
        return
    if pymodcls_of_attr(mod, nm) >= 0:
        pymod_from_add(bind, mod, nm, 3, "type[" + nm + "]")


def pymod_from_register(mod: str, nm: str) -> None:
    pymod_from_register_bind(mod, nm, nm)


def pymod_gen_const(m: IrMod, f: IrFn, mod: str, member: str) -> int:
    # 模块常量访问：load.global（extern 全局；常量值由模块 init 填充）。
    ci: int = pymod_const_idx(mod, member)
    if ci < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    gi: int = pymod_extern_global(m, mod, member, PY_CNST_TY[ci])
    return e_load_global(m, f, gi, PY_CNST_TY[ci])


def pymod_extern_global(m: IrMod, mod: str, member: str, ty: str) -> int:
    # 跨模块 extern 全局：debug 名 `mod.member`（asm 侧按点号拆出模块符号前缀）。
    return gadd(m, mod + "." + member, ty)


def pymod_emit_big_dec(m: IrMod, f: IrFn, txt: str) -> int:
    if txt[0:1] == "-":
        vb: int = e_const_big(m, f, big_norm_dec(txt[1:len(txt)]))
        rb: int = e_call_rt(m, f, "pa_big_neg", "big", [vb])
        rc_temp_push(m, f, rb)
        return rb
    return e_const_big(m, f, big_norm_dec(txt))


def pymod_default_emit(m: IrMod, f: IrFn, want: str, enc: str) -> int:
    ty: str = pymod_default_ty(enc)
    if enc == "n":
        v: int = e_const_none(m, f)
    elif enc[0:1] == "B":
        return pymod_emit_big_dec(m, f, enc[1:len(enc)])
    elif enc[0:1] == "u":
        txt_u: str = enc[1:len(enc)]
        if len(txt_u) > 3 and txt_u.endswith("u64"):
            txt_u = txt_u[0:len(txt_u) - 3]
        if want == "big":
            return pymod_emit_big_dec(m, f, txt_u)
        v = e_const_int_ty(m, f, parse_u64_text(txt_u), "u64")
    elif enc[0:1] == "i":
        if want == "big":
            return pymod_emit_big_dec(m, f, enc[1:len(enc)])
        v = e_const_int_ty(m, f, int(enc[1:len(enc)]), ty)
    elif enc[0:1] == "f":
        v = e_const_float(m, f, float(enc[1:len(enc)]))
    elif enc[0:1] == "b":
        bv: int = 0
        if enc == "b1":
            bv = 1
        v = e_const_bool(m, f, bv)
    elif enc[0:1] == "s":
        v = e_const_str(m, f, intern_str(m, enc[1:len(enc)]))
    elif enc[0:1] == "y":
        v = e_const_str_ty(m, f, intern_bytes(m, enc[1:len(enc)]), "bytes")
    else:
        unsup("模块函数默认值未建模")
        return -1
    if want == "big" and (ty == IR_INT or ty == "u64"):
        if ty == "u64":
            txt: str = enc[1:len(enc)]
            if len(txt) > 3 and txt.endswith("u64"):
                txt = txt[0:len(txt) - 3]
            return e_const_big(m, f, big_norm_dec(txt))
        if ty == IR_INT:
            return e_const_big(m, f, big_norm_dec(enc[1:len(enc)]))
    if ty == "":
        return v
    return coerce(m, f, v, ty, want)


def pymod_param_name(fi: int, i: int) -> str:
    ns: list[str] = PY_FN_PNAMES[fi]
    if i < len(ns):
        return ns[i]
    return ""


def pymod_call_value(m: IrMod, f: IrFn, callee: int, argv: list[int], ty: str) -> int:
    # stage0 lower 的间接调用 IR：`%d = call %f(%a, %b)`（无 call.rt 前缀）。
    body: str = "call " + vs(callee) + "("
    i: int = 0
    while i < len(argv):
        if i > 0:
            body += ", "
        body += vs(argv[i])
        i += 1
    body += ")"
    v: int = fn_def(m, f, ty, body)
    # setjmp1：用户间接调用 unknown 返回 → push_temp_unknown（临时栈释放；551_secrets 的 secrets.choice）。
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def pymod_call(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str,
               gi_bind: int) -> int:
    fi: int = pymod_fn_row(mod, member)
    if fi < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    params: list[str] = PY_FN_PARAMS[fi]
    defs: list[str] = PY_FN_DEFS[fi]
    ret: str = PY_FN_RET[fi]
    fty: str = pymod_ftype(params, defs, ret)
    gi: int = gi_bind
    callee: int = -1
    if gi_bind <= -2:
        # B03：函数内 from-import 的绑定是**局部槽**（slot = -gi_bind - 2）。
        callee = e_load_slot(m, f, -gi_bind - 2, fty)
    else:
        if gi < 0:
            # gi_bind < 0：普通 import 成员调用（extern 全局）；>= 0 是 from-import
            # 函数绑定（调用点 load 绑定槽，值在 import 语句处初始化为 extern 函数）。
            gi = pymod_extern_global(m, mod, member, fty)
        callee = e_load_global(m, f, gi, fty)
    args: list[Node] = maybe_grp(n, "args:")
    # 关键字实参（stage0 bind_args 同口径：IR 实参按**形参序**，但实参求值顺序
    # 是「先全部给定实参（位置序 + 关键字书写序），再按形参序补默认值」）。
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("keyword "):
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    # 位置形参个数（kwonly 前有 "*" 标记）。
    npos: int = 0
    while npos < len(params):
        if params[npos][0:1] == "*":
            break
        npos += 1
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    # Pass A1：位置实参按顺序求值（covunk：coerce 延迟到全部实参求值之后，
    # 与 stage0 bind_args 的「先求值、再按形参序转换」两遍序一致——此前逐参
    # 求值后立即 coerce 会让后续常量实参的 const 行序提前）。
    pos: int = 0
    vlist: int = -1
    vty: str = ""
    if npos < len(params):
        if params[npos][0:1] == "*":
            vty = params[npos][1:]
    while pos < len(args):
        if pos >= npos:
            # B03：*args 实参打包（stage0 bind_args 的 vararg_list；见 lower_pymodimp）。
            if vty == "":
                unsup("import " + mod + " member " + member + " (位置实参过多)")
            exp_v: str = m.expect
            m.expect = vty
            aty_v: str = expr_type(m, env, args[pos])
            av_v: int = gen_expr(m, f, env, args[pos])
            m.expect = exp_v
            vlist = pymod_va_arg(m, f, vlist, av_v, aty_v, vty)
            pos += 1
            continue
        pty0: str = params[pos]
        exp_p0: str = m.expect
        m.expect = pty0
        aty0: str = expr_type(m, env, args[pos])
        av0: int = gen_expr(m, f, env, args[pos])
        m.expect = exp_p0
        vals[pos] = av0
        hasv[pos] = 1
        atys[pos] = aty0
        pos += 1
    # Pass A2：关键字实参按书写顺序求值。
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        k2: int = 0
        while k2 < len(params):
            if params[k2] != "*":
                if pymod_param_name(fi, k2) == kw_name[j]:
                    pi = k2
            k2 += 1
        if pi < 0:
            unsup("import " + mod + " member " + member + " (未知关键字实参 " + kw_name[j] + ")")
        if hasv[pi] == 1:
            unsup("import " + mod + " member " + member + " (重复实参 " + kw_name[j] + ")")
        pty1: str = params[pi]
        exp_p1: str = m.expect
        m.expect = pty1
        aty1: str = expr_type(m, env, kw_node[j])
        av1: int = gen_expr(m, f, env, kw_node[j])
        m.expect = exp_p1
        vals[pi] = av1
        hasv[pi] = 1
        atys[pi] = aty1
        j += 1
    # Pass A3：全部实参求值后，按形参序统一 coerce（stage0 bind_args 两遍序）。
    i = 0
    while i < len(params):
        if hasv[i] == 1 and atys[i] != params[i]:
            # 模块链：容器元素域不同（list[int] → list[float]）走
            # stage0 bind_args 的 promote_container 重建（statistics.quantiles）。
            vals[i] = bind_coerce_ty(m, f, vals[i], atys[i], params[i])
            atys[i] = params[i]
        i += 1
    # Pass B：缺省的按形参序补 const（stage0 bind_args 的第二遍）。
    argv: list[int] = []
    i = 0
    while i < len(params):
        pty: str = params[i]
        if pty == "*":
            i += 1
            continue
        if pty.startswith("*"):
            # *args 形参：没收到实参也要传空容器（callee 形参槽必须有值）。
            if vlist < 0:
                vlist = pymod_va_empty(m, f, pty[1:])
            argv.append(vlist)
            i += 1
            continue
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup("import " + mod + " member " + member + " 默认值不可字面化")
                vals[i] = pymod_default_emit(m, f, pty, defs[i])
            else:
                unsup("import " + mod + " member " + member + " (实参不足)")
        argv.append(vals[i])
        i += 1
    pymod_box_unknown_float_args(m, f, params, hasv, atys, argv)
    v: int = pymod_call_value(m, f, callee, argv, ret)
    if ret != IR_NONE and is_heap(ret) == 1:
        rc_temp_push(m, f, v)
    specific: str = pymod_special_result(m, env, n, mod, member, ret)
    if specific != ret:
        return coerce(m, f, v, ret, specific)
    return v
