# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_cimport.py ——标准库 .cpya 的标量与借用缓冲区子集。
# 扩展到「项目自带 .cpya」（源文件同目录优先）+ 标量/简单指针/缓冲区签名映射。
# 顺序契约：lower_pymodcls.py → lower_cimport.py → lower_natcls.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接。
# ── R43-SPLIT-HEADER 结束 ──


def cabi_type(k: str) -> str:
    if k in ("i", "d", "u"):
        return IR_INT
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
    if k == "B":
        return IR_BOOL
    if k == "f":
        return IR_FLOAT
    if k == "F":
        return IR_FLOAT
    if k == "s":
        return IR_STR
    if k == "S":
        return IR_STR
    if k == "v":
        return IR_NONE
    if k == "b":
        return IR_INT
    if k == "P":
        return "int | None"
    if k == "l":
        return "list[float]"
    if k == "y":
        return "bytes"
    if k == "g":
        return "buffer[float]"
    unsup("cimport kind " + k)
    return ""


def cabi_elem_ty(k: str) -> str:
    # cptr_elem_type：ptr[T] 的 T 文本（默认 int，与 C++ 同口径）。
    if k == "d":
        return "i32"
    if k == "u":
        return "u32"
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
    if k == "F":
        return "f32"
    if k == "f":
        return "float"
    if k == "B":
        return "bool"
    return IR_INT


def cabi_ptr_elem_ty(n: Node) -> str:
    # ptr[T] -> T 文本；裸 ptr/非指针返回 ""（调用方按 int 兜底）。
    if n.kind == "LEAF" and n.head == "Name(ptr)":
        return IR_INT
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(ptr)":
            e: Node = n.kids[1]
            if is_name_expr(e):
                nm: str = head_args(e.head)
                if nm in CABI_STRUCTS:
                    return nm
                k: str = cabi_kind(e)
                if k != "?":
                    return cabi_elem_ty(k)
    return ""


def cabi_ret_ty(row: int) -> str:
    # 函数声明的返回类型文本：P = ptr[T] | None（T 来自 CABI_RET_ELEMS）。
    sig: str = CABI_SIGS[row]
    if sig.startswith("A"):
        return CABI_RETS[row]
    if sig.startswith("P"):
        e: str = IR_INT
        if row >= 0 and row < len(CABI_RET_ELEMS) and CABI_RET_ELEMS[row] != "":
            e = CABI_RET_ELEMS[row]
        return "ptr[" + e + "] | None"
    return cabi_type(sig[0])


def cabi_literal(n: Node, name: str) -> str:
    if n.kind == "CALL" and len(n.groups) == 2:
        fn: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fn) == 1 and fn[0].head == "Name(" + name + ")" and len(args) == 1:
            value: str = pymod_default_enc(args[0])
            if value.startswith("s"):
                return value[1:]
    unsup("cimport declaration: expected " + name + "(string)")
    return ""


def cabi_is_call(n: Node, name: str) -> int:
    # 判断是不是 name("...") 形态的调用（.cpya 的 cmodule/link 只这种形态）。
    if n.kind != "CALL" or len(n.groups) != 2:
        return 0
    fn: list[Node] = maybe_grp(n, "func:")
    if len(fn) != 1 or fn[0].head != "Name(" + name + ")":
        return 0
    return 1


def cabi_elem_view_ir(kind: str) -> str:
    # 数组字段的元素地址视图类型：宽度/符号供 ptr[T] 下标读写区分。
    if kind == "i":
        return "int"
    if kind == "d":
        return "i32"
    if kind == "u":
        return "u32"
    if kind == "W":
        return "u64"
    if kind == "x":
        return "i8"
    if kind == "X":
        return "u8"
    if kind == "h":
        return "i16"
    if kind == "H":
        return "u16"
    if kind == "B":
        return "bool"
    if kind == "f":
        return "float"
    if kind == "F":
        return "f32"
    if kind == "b":
        return "int | None"
    if kind.startswith("T"):
        return kind[1:]
    return ""

def cabi_array_elem_kind(k: str) -> str:
    p: int = k.find("_")
    if p <= 1 or p + 1 >= len(k):
        return ""
    return k[p + 1:]

def cabi_scalar_field_desc(nm: str) -> str:
    # .cpya 字段/声明里的 C 标量名 -> "<C种类码>\x1f<IR类型>"。
    sep: str = chr(31)
    if nm in ("int", "int64", "i64"):
        return "i" + sep + "int"
    if nm == "long":
        return ("d" if lower_is_win64() == 1 else "i") + sep + "int"
    if nm in ("int32", "i32"):
        return "d" + sep + "int"
    if nm in ("uint32", "u32"):
        return "u" + sep + "int"
    if nm in ("uint64", "u64"):
        return "W" + sep + "u64"
    if nm == "ulong":
        return ("u" + sep + "int") if lower_is_win64() == 1 else ("W" + sep + "u64")
    if nm in ("short", "int16", "i16"):
        return "h" + sep + "int"
    if nm in ("ushort", "uint16", "u16"):
        return "H" + sep + "int"
    if nm in ("char", "int8", "i8"):
        return "x" + sep + "int"
    if nm in ("uchar", "uint8", "u8"):
        return "X" + sep + "int"
    if nm == "bool":
        return "B" + sep + "bool"
    if nm in ("float", "float64", "f64", "double"):
        return "f" + sep + "float"
    if nm in ("float32", "f32"):
        return "F" + sep + "float"
    if nm == "ptr":
        return "b" + sep + "int | None"
    if nm in CABI_STRUCTS:
        return "T" + nm + sep + nm
    return ""

def cabi_field_ann(n: Node) -> str:
    # 字段/外部变量注解 -> "<种类码>\x1f<IR类型>"；不支持的形态返回空串。
    sep: str = chr(31)
    if is_name_expr(n):
        return cabi_scalar_field_desc(head_args(n.head))
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        base: Node = n.kids[0]
        idx: Node = n.kids[1]
        if base.kind == "LEAF" and idx.kind == "LEAF" and idx.head[0:9] == "Constant(":
            cnt: str = const_inner(idx.head)
            digits: bool = True
            ci: int = 0
            while ci < len(cnt):
                if cnt[ci] < "0" or cnt[ci] > "9":
                    digits = False
                ci += 1
            if cnt != "" and digits:
                bd: str = cabi_field_ann(base)
                if bd != "":
                    bp: list[str] = bd.split(sep)
                    ek: str = bp[0]
                    ev: str = cabi_elem_view_ir(ek)
                    if ev != "":
                        return "A" + cnt + "_" + ek + sep + "ptr[" + ev + "]"
        if base.kind == "LEAF" and base.head == "Name(ptr)":
            # ptr[T] 指针字段：值仍是 C 地址（Optional[int]），元素类型由
            # 接收者侧 ptr[T] 注解携带；字段本身不展开。
            return "b" + sep + "int | None"
    return ""

def cabi_struct_fields(st: Node, fnames: list[str], ftys: list[str],
                       fkinds: list[str], flags: list[int]) -> bool:
    # .cpya 的 class NAME: 字段注解 = C struct。字段按真实 C 位宽登记；
    # @union/@packed 通过 flags = [union, packed] 返回给布局函数。
    di: int = 0
    while di < len(st.decorators):
        dn: Node = st.decorators[di]
        if dn.kind == "LEAF" and dn.head == "Name(union)":
            flags[0] = 1
        elif dn.kind == "LEAF" and dn.head == "Name(packed)":
            flags[1] = 1
        else:
            return False
        di += 1
    body: list[Node] = []
    g: int = 0
    while g < len(st.groups):
        if st.groups[g].label == "body:":
            body = st.groups[g].kids
        g += 1
    i: int = 0
    while i < len(body):
        b: Node = body[i]
        if b.kind != "LABELED" or b.head != "AnnAssign":
            return False
        tg: list[Node] = maybe_grp(b, "target:")
        ag: list[Node] = maybe_grp(b, "annotation:")
        if len(tg) != 1 or len(ag) != 1 or tg[0].head[0:5] != "Name(":
            return False
        desc: str = cabi_field_ann(ag[0])
        if desc == "":
            return False
        dp: list[str] = desc.split(chr(31))
        fnames.append(head_args(tg[0].head))
        fkinds.append(dp[0])
        ftys.append(dp[1])
        i += 1
    return True


def cabi_field_ty(k: str) -> str:
    # C 标量种类 -> IR 类型；非标量（嵌套/数组）返回空让按值 ABI fail-closed。
    if k.startswith("T") or k.startswith("A"):
        return ""
    return cabi_elem_view_ir(k)

def cabi_struct_ann(n: Node) -> str:
    # 按值结构体注解（Name(struct)）-> struct 名；其余返回 ""。
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if nm in CABI_STRUCTS:
            return nm
    return ""


def cabi_struct_fp_mask(si: int) -> int:
    # SysV 八字节块分类：bit=1 表示该块含浮点字段（走 XMM）。
    # 只接受纯标量字段（嵌套/数组等复杂布局由 records 分支负责，未识别时
    # 返回 -1 让调用点 fail-closed）。
    if si < 0 or si >= len(STRUCTS):
        return -1
    n: int = (ST_SIZE[si] + 7) // 8
    mask: int = 0
    i: int = ST_FIRST[si]
    end: int = i + ST_N[si]
    while i < end:
        k: str = ST_F_KINDS[i]
        if k in ("f", "F"):
            b: int = ST_F_OFFS[i] // 8
            e: int = (ST_F_OFFS[i] + ST_F_SIZES[i] - 1) // 8
            while b <= e:
                if b < n:
                    mask = mask | (1 << b)
                b += 1
        elif cabi_field_ty(k) == "":
            return -1
        i += 1
    # float32 与整数共用同一个八字节块：SysV 要把该块拆到两个寄存器类，
    # stage0 也拒绝这种按值传递（同口径 fail-closed）。
    i = ST_FIRST[si]
    while i < end:
        if ST_F_KINDS[i] == "F":
            c: int = ST_F_OFFS[i] // 8
            j: int = ST_FIRST[si]
            while j < end:
                if j != i and ST_F_OFFS[j] // 8 == c and ST_F_KINDS[j] != "f" and ST_F_KINDS[j] != "F":
                    return -1
                j += 1
        i += 1
    return mask


def cabi_struct_code(nm: str) -> str:
    # call.extern 签名里的按值结构体码：A<size>.<mask>;（十进制；mask 的
    # bit i = 第 i 个 8 字节块是 SSE 类）。asm 侧按同一语法解析。
    si: int = struct_find(nm)
    if si < 0:
        return ""
    mask: int = cabi_struct_fp_mask(si)
    if mask < 0:
        return ""
    return "A" + str(ST_SIZE[si]) + "." + str(mask) + ";"


def cabi_sig_tokens(sig: str) -> list[str]:
    # 签名 -> 返回+实参 token（标量单字符；结构体 "A<size>.<mask>;"）。
    toks: list[str] = []
    i: int = 0
    while i < len(sig):
        c: str = sig[i]
        if c == "V":
            i += 1
            continue
        if c == "A":
            j: int = i + 1
            while j < len(sig) and sig[j] >= "0" and sig[j] <= "9":
                j += 1
            if j < len(sig) and sig[j] == ".":
                k: int = j + 1
                while k < len(sig) and sig[k] >= "0" and sig[k] <= "9":
                    k += 1
                if k < len(sig) and sig[k] == ";":
                    toks.append(sig[i:k + 1])
                    i = k + 1
                    continue
            return []
        if c == "C":
            # 回调实参 token："C<两位个数><返回码><参数码...>"（长度 4+n）。
            if i + 4 > len(sig):
                return []
            d1: int = ord(sig[i + 1]) - 48
            d2: int = ord(sig[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                return []
            n: int = d1 * 10 + d2
            if i + 4 + n > len(sig):
                return []
            toks.append(sig[i:i + 4 + n])
            i += 4 + n
            continue
        toks.append(c)
        i += 1
    return toks

def cabi_struct_tok(tok: str) -> list[int]:
    # "A<size>.<mask>;" -> [size, mask]；非法返回空表。
    if len(tok) < 5 or tok[0] != "A":
        return []
    p: int = tok.find(".")
    e: int = tok.find(";")
    if p <= 1 or e <= p + 1:
        return []
    return [int(tok[1:p]), int(tok[p + 1:e])]


def cabi_link_arg(v: str) -> str:
    # C++ normalize_link_arg：'-' 开头或像路径（含 '/' 或 .c/.a/.so/.o/.dylib
    # 结尾）原样传给链接器，其余按 -l<名字>。
    if v == "":
        return v
    if v[0] == "-":
        return v
    if v.find("/") >= 0 or v.find("\\") >= 0:
        return v
    if v.endswith(".c") or v.endswith(".a") or v.endswith(".so") or v.endswith(".o") or v.endswith(".dylib"):
        return v
    return "-l" + v


def cabi_resolve_link_file(v: str, cpyadir: str) -> str:
    # .cpya 里的 link("x.c") 是相对路径：C++ 先按 cwd 找，找不到再按 .cpya
    # 所在目录找（load_cpya 的 fallback）。自举的 cwd 是隔离包目录（不是仓库
    # 根），所以这里再向上逐级找同名相对路径，命中就返回绝对路径。
    if v == "" or v[0] == "-" or (v.find("/") < 0 and v.find("\\") < 0):
        return v
    if not (v.endswith(".c") or v.endswith(".a") or v.endswith(".so") or v.endswith(".o")):
        return v
    if exists(v):
        return v
    cand: str = cpyadir + "/" + v
    if exists(cand):
        return cand
    d: str = cpyadir
    i: int = 0
    while i < 8:
        d = pymod_dirname(d)
        if d == "":
            break
        cand = d + "/" + v
        if exists(cand):
            return cand
        i += 1
    return v


def cabi_add(key: str, sig: str, value: str) -> None:
    if key in CABI_NAMES:
        unsup("duplicate cimport declaration " + key)
    CABI_NAMES.append(key)
    CABI_SIGS.append(sig)
    CABI_VALUES.append(value)
    CABI_VARARGS.append(0)
    CABI_PNAMES.append("")
    CABI_RET_ELEMS.append("")
    CABI_RETS.append("")


def cabi_function(alias: str, st: Node) -> None:
    name: str = head_args(st.head)
    sym: str = name
    ret: list[Node] = maybe_grp(st, "returns:")
    body: list[Node] = maybe_grp(st, "body:")
    if len(ret) != 1 or len(body) != 1 or body[0].head != "Pass" or len(st.defaults) != 0:
        unsup("cimport function " + name)
    sig: str = cabi_kind(ret[0])
    relem: str = ""
    ret_struct: str = ""
    if sig == "@":
        ret_struct = cabi_struct_ann(ret[0])
        sig = cabi_struct_code(ret_struct)
        if sig == "":
            unsup("cimport struct return ABI " + name)
    if sig[0:1] == "C":
        unsup("cimport callback return type not supported")
    if sig == "b":
        # ptr[T] 返回 = C 地址。PyAdamas 侧是 Optional[int]（0 表示 NULL，
        # 可与 None 比较）；实参侧仍是裸地址（int）。用 "P" 区分返回值。
        sig = "P"
        relem = cabi_ptr_elem_ty(ret[0])
        if relem == "":
            relem = IR_INT
    varargs: int = 0
    pnames: list[str] = []
    for arg in st.args_info:
        if arg.kind != "arg":
            if arg.kind == "vararg":
                # *args = C 可变参数（printf(fmt, ...)）。可变实参按
                # 调用点的实参类型选编组（C++ method_cimport 的 varargs 分支）。
                varargs = 1
                continue
            unsup("cimport parameter " + arg.name)
        k: str = cabi_kind(arg.ann)
        if k == "@":
            code: str = cabi_struct_code(cabi_struct_ann(arg.ann))
            if code == "":
                unsup("cimport struct parameter ABI " + name)
            sig += code
        else:
            if k == "v":
                unsup("cimport void parameter")
            sig += k
        pnames.append(arg.name)
    decorated: bool = False
    for group in st.groups:
        if group.label == "decorator:":
            if decorated or len(group.kids) != 1:
                unsup("cimport decorators")
            sym = cabi_literal(group.kids[0], "extern")
            decorated = True
    if varargs == 1:
        # 可变参数标记放在返回码之后（asm 侧据此设 %al = 向量寄存器数）。
        sig = sig + "V"
    cabi_add(alias + "." + name, sig, sym)
    CABI_VARARGS[len(CABI_NAMES) - 1] = varargs
    CABI_PNAMES[len(CABI_NAMES) - 1] = chr(31).join(pnames)
    if sig[0:1] == "P":
        CABI_RET_ELEMS[len(CABI_NAMES) - 1] = relem
    CABI_RETS[len(CABI_NAMES) - 1] = ret_struct


def cabi_decls(name: str, alias: str, txt: str, cpyadir: str, link_args: list[str]) -> str:
    links: str = ""
    tree: Node = parse_source(txt)
    if len(tree.kids) == 0:
        unsup("empty cimport declaration " + name)
    saw_cmodule: bool = False
    # 先收集本文件的 struct 名（允许前向引用：C++ load_cpya 的 Pass 1/Pass 2
    # 同口径——字段类型可以引用稍后声明的 struct）。
    si: int = 0
    while si < len(tree.kids):
        sst: Node = tree.kids[si]
        if sst.kind == "CLASSDEF":
            sbody: list[Node] = []
            for sg in sst.groups:
                if sg.label == "body:":
                    sbody = sg.kids
            sopq: bool = True
            for sb in sbody:
                if sb.kind == "LABELED" and sb.head == "AnnAssign":
                    sopq = False
            if not sopq and head_args(sst.head) not in CABI_STRUCTS:
                CABI_STRUCTS.append(head_args(sst.head))
        si += 1
    # records：先按依赖顺序建 C struct/union 布局（嵌套值字段要求被嵌套
    # struct 已完整；前向引用暂时不可解时延后重试，仍不可解则留给调用点
    # fail-closed，声明期不整体拒绝）。
    pending: list[Node] = []
    si2: int = 0
    while si2 < len(tree.kids):
        sst2: Node = tree.kids[si2]
        if sst2.kind == "CLASSDEF":
            sbody2: list[Node] = []
            for sg2 in sst2.groups:
                if sg2.label == "body:":
                    sbody2 = sg2.kids
            hasf: bool = False
            for sb2 in sbody2:
                if sb2.kind == "LABELED" and sb2.head == "AnnAssign":
                    hasf = True
            if hasf:
                pending.append(sst2)
        si2 += 1
    while len(pending) > 0:
        nxt: list[Node] = []
        prog: bool = False
        pi: int = 0
        while pi < len(pending):
            stp: Node = pending[pi]
            if struct_find(head_args(stp.head)) < 0:
                fnl2: list[str] = []
                ftl2: list[str] = []
                fkl2: list[str] = []
                flg2: list[int] = [0, 0]
                if cabi_struct_fields(stp, fnl2, ftl2, fkl2, flg2):
                    if struct_define_flags(head_args(stp.head), fnl2, ftl2,
                                           fkl2, flg2[0], flg2[1]) >= 0:
                        prog = True
                    else:
                        nxt.append(stp)
                else:
                    nxt.append(stp)
            pi += 1
        pending = nxt
        if not prog:
            break
    i: int = 0
    while i < len(tree.kids):
        st: Node = tree.kids[i]
        if st.head == "ExprStmt" and cabi_is_call(st.kids[0], "cmodule"):
            # cmodule 可省略（默认从 cimport 名字推导）；写了必须一致。
            if saw_cmodule:
                unsup("duplicate cimport cmodule " + name)
            if cabi_literal(st.kids[0], "cmodule") != name:
                unsup("cimport module mismatch " + name)
            saw_cmodule = True
        elif st.head == "ExprStmt":
            link: str = cabi_literal(st.kids[0], "link")
            if link == "":
                unsup("cimport link " + str(st.head))
            larg: str = cabi_link_arg(cabi_resolve_link_file(link, cpyadir))
            links += "|" + larg
            if larg not in link_args:
                link_args.append(larg)
        elif st.kind == "FUNCDEF":
            cabi_function(alias, st)
        elif st.kind == "CLASSDEF":
            # 不透明句柄（class NAME: pass）无需布局；带字段 struct/union 的
            # 布局已在上面的依赖序预扫描里统一登记（含 @union/@packed）。
            pass
        elif st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            ann0: Node = grp(st, "annotation:")[0]
            ty: str = cabi_kind(ann0)
            vs0: list[Node] = maybe_grp(st, "value:")
            if len(vs0) == 0 or cabi_is_call(vs0[0], "extern_var"):
                # extern var —— C 全局变量。两种形态：注解无值
                # （符号名 = Python 名）或 NAME: T = extern_var("cname")
                # （符号名 = C 名）。C++ cimport.cpp 的 extern var 口径。
                if tg.head[0:5] != "Name(":
                    unsup("cimport extern var " + tg.head)
                vsym: str = head_args(tg.head)
                if len(vs0) == 1:
                    vsym = cabi_literal(vs0[0], "extern_var")
                # records：T[N] 外部全局数组 = 符号地址视图；其余沿用
                # 标量宽度码（cabi_load_extern/asm 按码决定装载或取址）。
                aenc: str = ty
                adesc: str = cabi_field_ann(ann0)
                if adesc != "":
                    ap: list[str] = adesc.split(chr(31))
                    if ap[0][0:1] == "A":
                        aenc = ap[0]
                cabi_add(alias + "." + head_args(tg.head), "#V", aenc + ":" + vsym)
                i += 1
                continue
            if ty == "?":
                unsup("cimport constant " + tg.head)
            if (ty != "i" and ty != "d" and ty != "u" and ty != "B" and
                    ty != "f" and ty != "s" and ty != "x" and ty != "X" and
                    ty != "h" and ty != "H" and ty != "W") or tg.head[0:5] != "Name(" or len(vs0) != 1:
                unsup("cimport constant " + tg.head)
            enc: str = pymod_default_enc(vs0[0])
            # 常量按**声明类型**编组（C++ cimport 的常量内联）：
            #   i/d/u -> 整数字面量；B -> 0/1；f -> 浮点字面量；s -> 字符串。
            # 值的编码前缀字母即 pymod_default_enc 的族标记。
            if ty == "f":
                if not enc.startswith("f"):
                    unsup("cimport float constant " + tg.head)
            elif ty == "s":
                if not enc.startswith("s"):
                    unsup("cimport string constant " + tg.head)
            elif ty == "B":
                if enc not in ("b1", "b0"):
                    unsup("cimport bool constant " + tg.head)
            else:
                if not enc.startswith("i"):
                    unsup("cimport integer constant " + tg.head)
            cabi_add(alias + "." + head_args(tg.head), "#", ty + ":" + enc)
        else:
            unsup("cimport declaration " + st.head)
        i += 1
    return links


def cabi_load(name: str, alias: str, srcpath: str, link_args: list[str]) -> str:
    sd: str = PY_CLI_STDLIB[0]
    local: str = pymod_dirname(srcpath)
    if local == "":
        local = "."
    # 源文件同目录优先（C++ load_cpya 的 source_dir 第一顺位）。
    # 项目自带 .cpya（tests/run/*.cpya 等）不要求进 CABI_MODULES 白名单。
    local_path: str = local + "/" + name + ".cpya"
    if pymod_is_file(local_path):
        if alias in CABI_ALIASES:
            unsup("cimport " + name)
        txt: str = read_source(local_path)
        CABI_ALIASES.append(alias)
        cabi_decls(name, alias, txt, local, link_args)
        return txt
    if sd == "" or name not in CABI_MODULES or alias in CABI_ALIASES:
        unsup("cimport " + name)
    path: str = sd + "/" + name + ".cpya"
    if not pymod_is_file(path):
        unsup("missing cimport declaration " + path)
    txt: str = read_source(path)
    CABI_ALIASES.append(alias)
    override: str = local + "/" + name + ".cpya"
    if local == sd or not pymod_is_file(override) or read_source(override) == txt:
        cabi_decls(name, alias, txt, sd, link_args)
        return txt
    # 允许项目自带标准接口的子集。只暴露本地声明的成员；符号、ABI 和链接项必须吻合。
    if name != "cblas":
        unsup("cimport local glue override " + name)
    start: int = len(CABI_NAMES)
    links: str = cabi_decls(name, "@" + alias, txt, sd, link_args)
    mid: int = len(CABI_NAMES)
    local_txt: str = read_source(override)
    if cabi_decls(name, alias, local_txt, local, link_args) != links:
        unsup("cimport local link mismatch " + name)
    i: int = mid
    while i < len(CABI_NAMES):
        j: int = start
        while j < mid and CABI_NAMES[j] != "@" + CABI_NAMES[i]:
            j += 1
        if j == mid or CABI_SIGS[j] != CABI_SIGS[i] or CABI_VALUES[j] != CABI_VALUES[i]:
            unsup("cimport local ABI mismatch " + CABI_NAMES[i])
        i += 1
    return txt + chr(31) + local_txt


def cabi_scan(body: list[Node], srcpath: str, link_args: list[str]) -> str:
    # 别名和签名仅属当前编译单元。返回声明内容，用于模块对象的缓存键。
    while len(CABI_NAMES) > 0:
        CABI_NAMES.pop()
        CABI_SIGS.pop()
        CABI_VALUES.pop()
        CABI_VARARGS.pop()
        CABI_PNAMES.pop()
        CABI_RET_ELEMS.pop()
    CABI_ALIASES.clear()
    CABI_STRUCTS.clear()
    CABI_RETS.clear()
    inputs: str = ""
    for st in body:
        if st.kind == "LEAF" and st.head[0:8] == "CImport ":
            parts: list[str] = st.head.split(" ")
            i: int = 1
            while i < len(parts):
                name: str = parts[i]
                alias: str = name
                i += 1
                if i + 1 < len(parts) and parts[i] == "as":
                    alias = parts[i + 1]
                    i += 2
                inputs += chr(31) + cabi_load(name, alias, srcpath, link_args)
    return inputs


def cabi_member(n: Node, env: Env, call: int) -> int:
    if len(CABI_ALIASES) == 0 or len(n.kids) != 1 or n.kids[0].head[0:5] != "Name(":
        return -1
    alias: str = head_args(n.kids[0].head)
    if alias not in CABI_ALIASES:
        return -1
    if env.find(alias) >= 0:
        unsup("shadowed cimport alias " + alias)
    key: str = alias + "." + n.head[11:len(n.head) - 1]
    i: int = 0
    while i < len(CABI_NAMES):
        if CABI_NAMES[i] == key:
            # 常量（"#"）/ extern var（"#V"）/ 函数（其他）：读与调用分开。
            if CABI_SIGS[i] == "#" or CABI_SIGS[i] == "#V":
                if call == 1:
                    unsup("cimport member kind " + key)
                return i
            if call == 0:
                unsup("cimport member kind " + key)
            return i
        i += 1
    unsup("cimport member " + key)
    return -1


def cabi_call(m: IrMod, f: IrFn, env: Env, n: Node, row: int) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    sig: str = CABI_SIGS[row]
    # 关键字实参按形参名补位（C++ method_cimport.cpp：位置实参在前，
    # 关键字按名字补齐；未命中的形参保持缺省）。
    kwmap: dict[str, Node] = {}
    for group in n.groups:
        if group.label[0:8] == "keyword ":
            kn: str = group.label[8:len(group.label) - 1]
            if kn == "**" or len(group.kids) != 1:
                unsup("cimport keyword " + CABI_NAMES[row])
            kwmap[kn] = group.kids[0]
        elif group.label != "args:" and group.label != "func:":
            unsup("cimport keyword " + CABI_NAMES[row])
    if len(kwmap) > 0:
        pnames: list[str] = CABI_PNAMES[row].split(chr(31))
        if len(pnames) == 1 and pnames[0] == "":
            pnames = []
        if len(args) > len(pnames):
            unsup("cimport keyword " + CABI_NAMES[row])
        ordered: list[Node] = []
        used: list[int] = []
        pi: int = 0
        while pi < len(pnames):
            if pi < len(args):
                ordered.append(args[pi])
                used.append(1)
            elif pnames[pi] in kwmap:
                ordered.append(kwmap[pnames[pi]])
                used.append(1)
            else:
                unsup("cimport missing argument " + CABI_NAMES[row])
            pi += 1
        for kn2 in kwmap:
            if kn2 not in pnames:
                unsup("cimport unknown keyword " + kn2)
        args = ordered
    if sig.find("?") >= 0:
        # 未建模的签名（回调/按值结构体等）：fail-closed 拒编。
        unsup("cimport unsupported signature " + CABI_NAMES[row])
    toks: list[str] = cabi_sig_tokens(sig)
    if not toks:
        unsup("cimport signature " + CABI_NAMES[row])
    # The first token describes the return value, including aggregate returns.
    nfixed: int = len(toks) - 1
    if CABI_VARARGS[row] == 1:
        if len(args) < nfixed:
            unsup("cimport arity " + CABI_NAMES[row])
    elif len(args) != nfixed:
        unsup("cimport arity " + CABI_NAMES[row])
    vals: list[int] = []
    abi: str = toks[0]
    i: int = 0
    while i < len(args):
        k: str = ""
        if i < nfixed:
            k = toks[i + 1]
        else:
            aty: str = expr_type(m, env, args[i])
            if aty == IR_FLOAT:
                k = "f"
            elif aty == IR_STR:
                k = "s"
            elif aty == IR_INT or aty == IR_BOOL:
                k = "i"
            else:
                unsup("cimport varargs argument " + str(i + 1))

        v: int = gen_expr(m, f, env, args[i])
        got: str = fn_vty(f, v)
        if i < nfixed and k[0:1] == "A":
            # 按值结构体实参：实参必须就是同布局的值类型 struct（stage0
            # typecheck 同口径；ptr[struct]/其它类型拒绝）。
            stv: list[int] = cabi_struct_tok(k)
            gs: int = struct_find(got)
            if len(stv) != 2 or gs < 0 or ST_SIZE[gs] != stv[0] or cabi_struct_fp_mask(gs) != stv[1]:
                unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) +
                      ": struct ABI mismatch, got " + got)
            vals.append(v)
            abi += k
            i += 1
            continue
        ck: str = k
        if k[0:1] == "C":
            # C 回调实参：必须是 PyAdamas 函数值，签名按 .cpya 声明校验；
            # codegen 把闭包登记到签名槽，实参换成跳板地址。
            cabi_cb_check(k, got, CABI_NAMES[row], i + 1)
            vals.append(v)
            abi += ck
            i += 1
            continue
        if k == "b":
            # ptr/ptr[T] 实参：地址（int）或连续缓冲区（list/bytes/buffer）。
            # 编组按**实参类型**选（C++ method_cimport.cpp 的 cargs 口径）：
            #   list[*] -> 元素指针（+16 取 data）、bytes -> uint8_t*（+24）、
            #   buffer -> 连续 data（+8）；
            #   其余按地址（int）直传。
            if got[0:5] == "list[":
                ck = "l"
            elif got == "bytes":
                ck = "y"
            elif got == "buffer[float]" or got == "buffer[int]":
                ck = "g"
            else:
                ck = "b"
        if ck == "l" or ck == "y" or ck == "g":
            # 缓冲区实参：对象指针原样交给 codegen（codegen 按 kind 取 data）。
            if ck == "l" and got != "list[float]" and got != "list[int]":
                unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected list, got " + got)
            if ck == "y" and got != "bytes":
                unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected bytes, got " + got)
            if ck == "g" and got != "buffer[float]" and got != "buffer[int]":
                unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected buffer, got " + got)
        elif (ck == "f" or ck == "F") and (got == IR_INT or is_fixed_wide_ty(got)):
            v = coerce(m, f, v, got, IR_FLOAT)
        elif ck == "S":
            # Optional[str] 实参：None -> NULL（0），str -> char*。
            # C++ CKind::OptStr：NULL 原样传（不 deref）。
            if got == IR_NONE:
                v = e_const_int(m, f, 0)
            elif got != IR_STR:
                unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected str, got " + got)
        else:
            if ck == "b":
                # ptr/ptr[T] 形参接受任意 C 指针（ptr[T]/Optional[int]）与整数地址；
                # 与 C++ CKind::Ptr 的 coerce(..., t_int()) 同口径收窄成裸地址。
                if (ty_ptr_inner(got) == "" and got != IR_INT and
                        ty_opt_inner(got) != IR_INT and got != IR_NONE):
                    unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected ptr, got " + got)
                v = coerce(m, f, v, got, IR_INT)
                got = IR_INT
            want = cabi_type(ck)
            if got != want and (is_fixed_wide_ty(want) or want == "u64"):
                # 定宽形参：实参按宽度/符号截断（char/short/... 的 C ABI）。
                v = coerce(m, f, v, got, want)
                got = want
            if got != want:
                # C 指针实参（Optional[int] 形态）传给 ptr 形参：收窄成裸地址
                # （C++ CKind::Ptr：coerce(v, aty, t_int())）。
                if got != want:
                    unsup("cimport " + CABI_NAMES[row] + " argument " + str(i + 1) + ": expected " + want + ", got " + got)
        vals.append(v)
        abi += ck
        i += 1
    if CABI_VARARGS[row] == 1:
        abi = abi + "V"
    # ABI 编入操作数，优化/重解析后仍能识别指针编组；不依赖当前模块的全局表。
    text: str = "call.extern " + abi + "_" + CABI_VALUES[row] + "(" + rt_args(vals) + ")"
    if sig[0] == "v":
        fn_emit(m, f, "call.extern", "_ = " + text)
        return e_const_none(m, f)
    if sig[0] == "A":
        result: int = fn_def(m, f, CABI_RETS[row], text)
        rc_temp_push(m, f, result)
        return result
    result: int = fn_def(m, f, cabi_ret_ty(row), text)
    if sig[0] == "s":
        rc_temp_push_borrowed(m, f, result)
    return result


# An unprototyped C call is word-returning unless it has a float argument
# or a direct scalar result annotation. Never carry the enclosing expectation
# into nested calls. The resolved pointer is an extra IR operand, not a C arg.
def lazy_result(m: IrMod, env: Env, n: Node) -> str:
    if n.params[0:9] == "lazy_ret:":
        return n.params[9:]
    args: list[Node] = maybe_grp(n, "args:")
    for arg in args:
        if expr_type(m, env, arg) == IR_FLOAT:
            return IR_FLOAT
    return IR_INT


def lazy_invoke(m: IrMod, f: IrFn, env: Env, n: Node, symbol: str, handle: int) -> int:
    if call_has_keywords(n) == 1:
        unsup("C symbol keyword arguments")
    ret: str = lazy_result(m, env, n)
    code: str = "i"
    if ret == IR_STR:
        code = "s"
    elif ret == IR_FLOAT:
        code = "f"
    elif ret == IR_BOOL:
        code = "B"
    elif ret != IR_INT:
        unsup("unsupported C symbol return " + ret)
    argv: list[int] = []
    args: list[Node] = maybe_grp(n, "args:")
    for arg in args:
        ty: str = expr_type(m, env, arg)
        if ty == IR_FLOAT:
            code += "f"
        elif ty == IR_STR:
            code += "s"
        elif ty == IR_INT or ty == IR_BOOL:
            code += "i"
        else:
            unsup("unprototyped C argument " + ty)
        argv.append(gen_expr(m, f, env, arg))
    name: int = e_const_str(m, f, intern_str(m, symbol))
    seek: str = "is_pa_c_sym_default(" + rt_args([name]) + ")"
    if handle >= 0:
        seek = "iis_pa_c_sym_handle(" + rt_args([handle, name]) + ")"
    addr: int = fn_def(m, f, IR_INT, "call.extern " + seek)
    argv.append(addr)
    call: str = "call.extern Z" + code + "V_" + symbol + "(" + rt_args(argv) + ")"
    result: int = fn_def(m, f, ret, call)
    if ret == IR_STR:
        rc_temp_push_borrowed(m, f, result)
    return result
# ──导入类基类（用户类继承模块类）的布局/方法槽/vtable/super 基础设施 ──
# 口径 = stage0 cpp-final:src/typecheck/classdef.cpp reserve_imported_method_slots +
# cpp-final:src/lower/class_lower.cpp 的 vtable_ext + cpp-final:src/backend/codegen.cpp 的 .Lvtmetaext，
# 以及 cpp-final:src/lower/method/method.cpp 的 imported class static/class method 调用。
def pymodcls_ms_symbol(mod: str, cls: str, slot: int) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$ms$" + cls + "$" + str(slot)
def pymodcls_vt_symbol(mod: str, cls: str) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$vt$" + cls
def pymodcls_os_symbol(mod: str, cls: str) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$os$" + cls
def pymodcls_mro_list(pci: int) -> list[int]:
    # 模块类单继承链（叶→根）：PM_C_BASE 在 finalize 后已就绪。
    out: list[int] = []
    cur: int = pci
    while cur >= 0 and cur < len(PM_C_KEY):
        out.append(cur)
        cur = pymodcls_base_ci(cur)
    return out
def pymodcls_all_fields(pci: int) -> tuple[list[str], list[str]]:
    # 基类完整字段布局（根→叶；与 PM_C_FBASE 的偏移口径一致）。
    chain: list[int] = pymodcls_mro_list(pci)
    names: list[str] = []
    tys: list[str] = []
    i: int = len(chain) - 1
    while i >= 0:
        c: int = chain[i]
        j: int = 0
        while j < len(PM_C_FNAMES[c]):
            names.append(PM_C_FNAMES[c][j])
            tys.append(PM_C_FTYS[c][j])
            j += 1
        i -= 1
    return (names, tys)
def pymodcls_ext_bases(pci: int) -> list[ExtBase]:
    # 每个导入祖先一份运行期镜像（MRO 顺序：叶→根）。
    out: list[ExtBase] = []
    chain: list[int] = pymodcls_mro_list(pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        out.append(ExtBase(PM_C_MOD[c], PM_C_NAME[c]))
        i += 1
    return out
def pymodcls_method_key(row: int) -> str:
    k: int = PM_M_KIND[row]
    if k == 3:
        return "@get:" + PM_M_NAME[row]
    if k == 4:
        return "@set:" + PM_M_NAME[row]
    if k == 5:
        return "@del:" + PM_M_NAME[row]
    return PM_M_NAME[row]
def pymodcls_reserve_slots(pci: int) -> None:
    # 定义模块的槽号原样预留（stage0 的跨模块槽一致性要求）。
    chain: list[int] = pymodcls_mro_list(pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        k: int = PM_C_MS[c]
        e: int = PM_C_MS[c] + PM_C_MN[c]
        while k < e:
            if PM_M_SLOT[k] >= 0:
                slot_reserve(pymodcls_method_key(k), PM_M_SLOT[k])
            k += 1
        i += 1
def pymodcls_lk_merge(ci: Cls) -> None:
    # 导入基类方法进用户类的查找表：lk_owner = -2-pci，lk_own = PM 行号。
    pci: int = ci.modcls_base_ci
    chain: list[int] = pymodcls_mro_list(pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        k: int = PM_C_MS[c]
        e: int = PM_C_MS[c] + PM_C_MN[c]
        while k < e:
            if PM_M_KIND[k] == 3 or PM_M_KIND[k] == 4 or PM_M_KIND[k] == 5:
                k += 1
                continue
            if cls_lk_find(ci, PM_M_NAME[k]) < 0:
                ps: list[str] = []
                ns: list[str] = []
                j: int = 0
                while j < len(PM_M_PTYS[k]):
                    ps.append(PM_M_PTYS[k][j])
                    ns.append(PM_M_PNAMES[k][j])
                    j += 1
                ci.lk_names.append(PM_M_NAME[k])
                ci.lk_slots.append(PM_M_SLOT[k])
                ci.lk_rets.append(PM_M_RET[k])
                ci.lk_ptys.append(ps)
                ci.lk_pnames.append(ns)
                ci.lk_own.append(k)
                ci.lk_owner.append(-2 - pci)
                ci.lk_kinds.append(PM_M_KIND[k])
            k += 1
        i += 1
def pymodcls_fill_vtable(ci: Cls) -> None:
    # 导入方法槽的外部实现符号（MRO 叶→根，先到先得；本类覆盖稍后清空）。
    chain: list[int] = pymodcls_mro_list(ci.modcls_base_ci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        k: int = PM_C_MS[c]
        e: int = PM_C_MS[c] + PM_C_MN[c]
        while k < e:
            if PM_M_KIND[k] == 0 and PM_M_SLOT[k] >= 0:
                s: int = PM_M_SLOT[k]
                if s < len(ci.vtable_ext) and ci.vtable_ext[s] == "":
                    ci.vtable_ext[s] = pymodcls_ms_symbol(PM_C_MOD[c], PM_C_NAME[c], s)
            k += 1
        i += 1
def pymodcls_method_owner(pci: int, name: str) -> int:
    # 方法实现所属的模块类（叶→根，返回 PM 方法行号；-1 = 没有）。
    chain: list[int] = pymodcls_mro_list(pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        k: int = PM_C_MS[c]
        e: int = PM_C_MS[c] + PM_C_MN[c]
        while k < e:
            if PM_M_NAME[k] == name and (PM_M_KIND[k] == 0 or PM_M_KIND[k] == 1 or PM_M_KIND[k] == 2):
                return k
            k += 1
        i += 1
    return -1
def pymodcls_class_ref(n: Node, pci: int) -> bool:
    # 类接收者判定：from-import 的类名 / mod.Cls（实例接收者不在此列）。
    if pymodcls_expr_class(n) == pci:
        return True
    if is_name_expr(n):
        r: int = pymod_from_row(head_args(n.head))
        if r >= 0 and PY_FROM_KIND[r] == 3:
            if pymodcls_of_attr(PY_FROM_MOD[r], PY_FROM_MEM[r]) == pci:
                return True
        return False
    if is_attribute_expr(n):
        m0: str = pymod_node_module(n.kids[0])
        if m0 == "":
            return False
        mem: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(m0, mem) == pci:
            return True
    return False
def pymodcls_class_object(m: IrMod, f: IrFn, pci: int) -> int:
    # 导入类的运行期类对象（ctorm vtable + 限定名）：cls.method() 的 cls 实参。
    mod: str = PM_C_MOD[pci]
    nm: str = PM_C_NAME[pci]
    fty: str = pymodcls_ctor_ty(pci)
    gi: int = gadd(m, pymodcls_symbol(mod, nm), fty)
    ctor: int = e_load_global(m, f, gi, fty)
    vt: int = fn_def(m, f, IR_INT, "class.extaddr " + pymodcls_vt_symbol(mod, nm))
    cid: int = e_const_int(m, f, 0)
    qn: int = e_const_str(m, f, intern_str(m, mod + "." + nm))
    cty: str = "type[" + nm + "]"
    obj: int = e_call_rt(m, f, "pa_class_new", cty, [cid, ctor, vt, qn])
    rc_temp_push_borrowed(m, f, obj)
    return obj
def pymodcls_ext_ret_code(ret: str) -> str:
    if ret == IR_NONE:
        return "v"
    if ret == IR_FLOAT:
        return "f"
    if ret == IR_INT:
        return "i"
    if ret == IR_BOOL:
        return "B"
    return "P"
def pymodcls_ext_arg_code(ty: str) -> str:
    # 模块类方法的 ABI：标量在整型寄存器（对象/容器都是机器字指针），
    # float 单独走 xmm（PyAdamas ABI 口径）。
    if ty == IR_FLOAT:
        return "f"
    return "i"
def pymodcls_static_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                         ci: int, attr: str) -> int:
    # 导入类的 staticmethod/classmethod 调用（stage0 imported class 分支）。
    row: int = pymodcls_method_owner(ci, attr)
    if row < 0:
        unsup("module class " + PM_C_NAME[ci] + " has no method " + attr)
    kind: int = PM_M_KIND[row]
    if kind != 1 and kind != 2:
        unsup("module class " + PM_C_NAME[ci] + "." + attr + " is not static/class")
    if not pymodcls_class_ref(fn0.kids[0], ci):
        # 实例接收者上的 staticmethod/classmethod：实例先求值（副作用与
        # 求值顺序），方法体不吃 self，classmethod 传静态类对应的类对象。
        rt0: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
        rpci: int = pymodcls_by_ty(rt0)
        if rpci < 0:
            unsup("module class " + PM_C_NAME[ci] + "." + attr +
                  " static/class method on non-class receiver")
        gen_expr(m, f, env, fn0.kids[0])
    ret: str = PM_M_RET[row]
    if ret == "":
        unsup("module class " + PM_C_NAME[ci] + "." + attr +
              " return type not annotated (inference not modeled)")
    diag: str = "module class " + PM_C_NAME[ci] + "." + attr
    more: list[int] = pymodcls_bind_args(m, f, env, n, PM_M_PTYS[row],
                                        PM_M_DEFS[row], PM_M_PNAMES[row], diag)
    argv: list[int] = []
    if kind == 2:
        argv.append(pymodcls_class_object(m, f, ci))
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    decl: int = row
    dmod: str = PM_C_MOD[ci]
    dcls: str = PM_C_NAME[ci]
    k: int = 0
    chain: list[int] = pymodcls_mro_list(ci)
    while k < len(chain):
        c: int = chain[k]
        s: int = PM_C_MS[c]
        e: int = PM_C_MS[c] + PM_C_MN[c]
        while s < e:
            if s == row:
                dmod = PM_C_MOD[c]
                dcls = PM_C_NAME[c]
            s += 1
        k += 1
    sym: str = pymodcls_ms_symbol(dmod, dcls, PM_M_SLOT[decl])
    abi: str = pymodcls_ext_ret_code(ret)
    i = 0
    while i < len(argv):
        abi += pymodcls_ext_arg_code(fn_vty(f, argv[i]))
        i += 1
    text: str = "call.extern " + abi + "_" + sym + "(" + rt_args(argv) + ")"
    if ret == IR_NONE:
        fn_emit(m, f, "call.extern", "_ = " + text)
        return e_const_none(m, f)
    res: int = fn_def(m, f, ret, text)
    rc_method_result(m, f, res, ret)
    return res
