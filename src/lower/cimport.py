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
    # 未指定元素类型的指针默认指向 int。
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


def cabi_ptr_elem_ty(table: CDeclarations, n: Node) -> str:
    # ptr[T] -> T 文本；裸 ptr/非指针返回 ""（调用方按 int 兜底）。
    if n.kind == "LEAF" and n.head == "Name(ptr)":
        return IR_INT
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(ptr)":
            e: Node = n.kids[1]
            if is_name_expr(e):
                nm: str = head_args(e.head)
                if nm in table.structs:
                    return nm
                k: str = cabi_kind(table, e)
                if k != "?":
                    return cabi_elem_ty(k)
    return ""


def cabi_ret_ty(entry: CDeclaration) -> str:
    if entry.signature.startswith("A"):
        return entry.result_struct
    if entry.signature.startswith("P"):
        elem: str = entry.pointee if entry.pointee != "" else IR_INT
        return "ptr[" + elem + "] | None"
    return cabi_type(entry.signature[0])


def cabi_literal(n: Node, name: str) -> str:
    if n.kind == "CALL" and len(n.groups) == 2:
        fn: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fn) == 1 and fn[0].head == "Name(" + name + ")" and len(args) == 1:
            value: str = literal_default_enc(args[0])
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

def cabi_scalar_field_desc(table: CDeclarations, nm: str) -> str:
    # .cpya 字段/声明里的 C 标量名 -> "<C种类码>\x1f<IR类型>"。
    sep: str = chr(31)
    if nm in ("int", "int64", "i64"):
        return "i" + sep + "int"
    if nm == "long":
        return ("d" if table.win64 == 1 else "i") + sep + "int"
    if nm in ("int32", "i32"):
        return "d" + sep + "int"
    if nm in ("uint32", "u32"):
        return "u" + sep + "int"
    if nm in ("uint64", "u64"):
        return "W" + sep + "u64"
    if nm == "ulong":
        return ("u" + sep + "int") if table.win64 == 1 else ("W" + sep + "u64")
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
    if nm in table.structs:
        return "T" + nm + sep + nm
    return ""

def cabi_field_ann(table: CDeclarations, n: Node) -> str:
    # 字段/外部变量注解 -> "<种类码>\x1f<IR类型>"；不支持的形态返回空串。
    sep: str = chr(31)
    if is_name_expr(n):
        return cabi_scalar_field_desc(table, head_args(n.head))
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
                bd: str = cabi_field_ann(table, base)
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

def cabi_struct_fields(table: CDeclarations, st: Node, fnames: list[str], ftys: list[str],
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
        desc: str = cabi_field_ann(table, ag[0])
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

def cabi_struct_ann(table: CDeclarations, n: Node) -> str:
    # 按值结构体注解（Name(struct)）-> struct 名；其余返回 ""。
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if nm in table.structs:
            return nm
    return ""


def cabi_struct_fp_mask(table: CDeclarations, si: int) -> int:
    # SysV 每个八字节块占一位，浮点块使用 XMM；复杂聚合不按标量传递。
    if si < 0 or si >= len(table.layouts):
        return -1
    layout: CLayout = table.layouts[si]
    mask: int = 0
    for field in layout.fields:
        if field.kind in ("f", "F"):
            for part in range(field.offset // 8, (field.offset + field.size + 7) // 8):
                mask = mask | (1 << part)
        elif cabi_field_ty(field.kind) == "":
            return -1
    for small in layout.fields:
        if small.kind == "F":
            for other in layout.fields:
                if other.offset // 8 == small.offset // 8 and other.kind not in ("f", "F"):
                    return -1
    return mask


def cabi_struct_code(table: CDeclarations, nm: str) -> str:
    # call.extern 签名里的按值结构体码：A<size>.<mask>;（十进制；mask 的
    # bit i = 第 i 个 8 字节块是 SSE 类）。asm 侧按同一语法解析。
    si: int = struct_find(table, nm)
    if si < 0:
        return ""
    mask: int = cabi_struct_fp_mask(table, si)
    if mask < 0:
        return ""
    return "A" + str(table.layouts[si].size) + "." + str(mask) + ";"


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
    # 链接器选项和路径原样保留，裸库名转换为 -l<名字>。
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
    # 相对路径依次按工作目录、声明目录及其祖先目录解析，支持隔离构建。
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


def cabi_add(table: CDeclarations, key: str, sig: str, value: str) -> CDeclaration:
    return table.add(key, sig, value)


def cabi_function(table: CDeclarations, alias: str, st: Node) -> None:
    name: str = head_args(st.head)
    sym: str = name
    ret: list[Node] = maybe_grp(st, "returns:")
    body: list[Node] = maybe_grp(st, "body:")
    if len(ret) != 1 or len(body) != 1 or body[0].head != "Pass" or len(st.defaults) != 0:
        unsup("cimport function " + name)
    sig: str = cabi_kind(table, ret[0])
    relem: str = ""
    ret_struct: str = ""
    if sig == "@":
        ret_struct = cabi_struct_ann(table, ret[0])
        sig = cabi_struct_code(table, ret_struct)
        if sig == "":
            unsup("cimport struct return ABI " + name)
    if sig[0:1] == "C":
        unsup("cimport callback return type not supported")
    if sig == "b":
        # ptr[T] 返回 = C 地址。PyAdamas 侧是 Optional[int]（C 侧 NULL=0，FFI 边界
        # 经 pa_dyn_from_optional 包成 pa_dyn_none() 单例，可与 None 比较）；实参侧
        # 仍是裸地址（int）。用 "P" 区分返回值。
        sig = "P"
        relem = cabi_ptr_elem_ty(table, ret[0])
        if relem == "":
            relem = IR_INT
    varargs: int = 0
    pnames: list[str] = []
    for arg in st.args_info:
        if arg.kind != "arg":
            if arg.kind == "vararg":
                # 可变参数按调用点的实参类型编组。
                varargs = 1
                continue
            unsup("cimport parameter " + arg.name)
        k: str = cabi_kind(table, arg.ann)
        if k == "@":
            code: str = cabi_struct_code(table, cabi_struct_ann(table, arg.ann))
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
    entry: CDeclaration = cabi_add(table, alias + "." + name, sig, sym)
    entry.varargs = varargs
    entry.params = pnames
    entry.pointee = relem
    entry.result_struct = ret_struct


def cabi_decls(table: CDeclarations, name: str, alias: str, txt: str, cpyadir: str, link_args: list[str]) -> str:
    links: str = ""
    tree: Node = parse_source(txt)
    if len(tree.kids) == 0:
        unsup("empty cimport declaration " + name)
    saw_cmodule: bool = False
    # 先登记结构体名，再解析字段，允许引用后声明的结构体。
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
            if not sopq and head_args(sst.head) not in table.structs:
                table.structs.add(head_args(sst.head))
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
            if struct_find(table, head_args(stp.head)) < 0:
                fnl2: list[str] = []
                ftl2: list[str] = []
                fkl2: list[str] = []
                flg2: list[int] = [0, 0]
                if cabi_struct_fields(table, stp, fnl2, ftl2, fkl2, flg2):
                    if struct_define_flags(table, head_args(stp.head), fnl2, ftl2,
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
            cabi_function(table, alias, st)
        elif st.kind == "CLASSDEF":
            # 不透明句柄（class NAME: pass）无需布局；带字段 struct/union 的
            # 布局已在上面的依赖序预扫描里统一登记（含 @union/@packed）。
            pass
        elif st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            ann0: Node = grp(st, "annotation:")[0]
            ty: str = cabi_kind(table, ann0)
            vs0: list[Node] = maybe_grp(st, "value:")
            if len(vs0) == 0 or cabi_is_call(vs0[0], "extern_var"):
                # extern var —— C 全局变量。两种形态：注解无值
                # （符号名 = Python 名）或 NAME: T = extern_var("cname")
                # （符号名由声明指定）。
                if tg.head[0:5] != "Name(":
                    unsup("cimport extern var " + tg.head)
                vsym: str = head_args(tg.head)
                if len(vs0) == 1:
                    vsym = cabi_literal(vs0[0], "extern_var")
                # records：T[N] 外部全局数组 = 符号地址视图；其余沿用
                # 标量宽度码（cabi_load_extern/asm 按码决定装载或取址）。
                aenc: str = ty
                adesc: str = cabi_field_ann(table, ann0)
                if adesc != "":
                    ap: list[str] = adesc.split(chr(31))
                    if ap[0][0:1] == "A":
                        aenc = ap[0]
                cabi_add(table, alias + "." + head_args(tg.head), "#V", aenc + ":" + vsym)
                i += 1
                continue
            if ty == "?":
                unsup("cimport constant " + tg.head)
            if (ty != "i" and ty != "d" and ty != "u" and ty != "B" and
                    ty != "f" and ty != "s" and ty != "x" and ty != "X" and
                    ty != "h" and ty != "H" and ty != "W") or tg.head[0:5] != "Name(" or len(vs0) != 1:
                unsup("cimport constant " + tg.head)
            enc: str = literal_default_enc(vs0[0])
            # 常量按声明类型编码，不按字面量推断。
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
                if ty == "W" and enc.startswith("u") and enc.endswith("u64"):
                    enc = "i" + enc[1:]
                if not enc.startswith("i"):
                    unsup("cimport integer constant " + tg.head)
            cabi_add(table, alias + "." + head_args(tg.head), "#", ty + ":" + enc)
        else:
            unsup("cimport declaration " + st.head)
        i += 1
    return links


def cabi_load(table: CDeclarations, name: str, alias: str, srcpath: str, link_args: list[str]) -> str:
    sd: str = table.stdlib
    local: str = pymod_dirname(srcpath)
    if local == "":
        local = "."
    # 优先读取源文件同目录中的项目声明。
    local_path: str = local + "/" + name + ".cpya"
    if pymod_is_file(local_path):
        if alias in table.aliases:
            unsup("cimport " + name)
        txt: str = read_source(local_path)
        table.aliases.add(alias)
        cabi_decls(table, name, alias, txt, local, link_args)
        return txt
    if sd == "" or name not in CABI_MODULES or alias in table.aliases:
        unsup("cimport " + name)
    path: str = sd + "/" + name + ".cpya"
    if not pymod_is_file(path):
        unsup("missing cimport declaration " + path)
    txt: str = read_source(path)
    table.aliases.add(alias)
    override: str = local + "/" + name + ".cpya"
    if local == sd or not pymod_is_file(override) or read_source(override) == txt:
        cabi_decls(table, name, alias, txt, sd, link_args)
        return txt
    # 允许项目自带标准接口的子集。只暴露本地声明的成员；符号、ABI 和链接项必须吻合。
    if name != "cblas":
        unsup("cimport local glue override " + name)
    start: int = len(table.rows)
    links: str = cabi_decls(table, name, "@" + alias, txt, sd, link_args)
    mid: int = len(table.rows)
    local_txt: str = read_source(override)
    if cabi_decls(table, name, alias, local_txt, local, link_args) != links:
        unsup("cimport local link mismatch " + name)
    for i in range(mid, len(table.rows)):
        local_entry: CDeclaration = table.rows[i]
        j: int = table.index.get("@" + local_entry.key, -1)
        if j < start or j >= mid:
            unsup("cimport local ABI mismatch " + local_entry.key)
        ref: CDeclaration = table.rows[j]
        if ref.signature != local_entry.signature or ref.value != local_entry.value:
            unsup("cimport local ABI mismatch " + local_entry.key)
    return txt + chr(31) + local_txt


def cabi_scan(options: LowerOptions, body: list[Node], srcpath: str, link_args: list[str]) -> str:
    # Cache probes need link inputs but must not publish bindings to another module.
    return cabi_scan_into(CDeclarations(), options, body, srcpath, link_args)


def cabi_scan_into(table: CDeclarations, options: LowerOptions, body: list[Node],
                   srcpath: str, link_args: list[str]) -> str:
    table.win64 = options.win64
    table.stdlib = options.stdlib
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
                inputs += chr(31) + cabi_load(table, name, alias, srcpath, link_args)
    return inputs


def cabi_member(m: IrMod, n: Node, env: Env, call: int) -> int:
    table: CDeclarations = m.semantic.c_imports
    if len(table.aliases) == 0 or len(n.kids) != 1 or n.kids[0].head[0:5] != "Name(":
        return -1
    alias: str = head_args(n.kids[0].head)
    if alias not in table.aliases:
        return -1
    if env.find(alias) >= 0:
        unsup("shadowed cimport alias " + alias)
    key: str = alias + "." + n.head[11:len(n.head) - 1]
    i: int = table.index.get(key, -1)
    if i < 0:
        unsup("cimport member " + key)
    is_value: bool = table.rows[i].signature in ("#", "#V")
    if is_value == (call == 1):
        unsup("cimport member kind " + key)
    return i


def cabi_call(m: IrMod, f: IrFn, env: Env, n: Node, row: int) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    entry: CDeclaration = m.semantic.c_imports.rows[row]
    sig: str = entry.signature
    # 先绑定位置实参，再按声明中的形参名补齐关键字。
    kwmap: dict[str, Node] = {}
    for group in n.groups:
        if group.label[0:8] == "keyword ":
            kn: str = group.label[8:len(group.label) - 1]
            if kn == "**" or len(group.kids) != 1:
                unsup("cimport keyword " + entry.key)
            kwmap[kn] = group.kids[0]
        elif group.label != "args:" and group.label != "func:":
            unsup("cimport keyword " + entry.key)
    if len(kwmap) > 0:
        pnames: list[str] = entry.params
        if len(args) > len(pnames):
            unsup("cimport keyword " + entry.key)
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
                unsup("cimport missing argument " + entry.key)
            pi += 1
        for kn2 in kwmap:
            if kn2 not in pnames:
                unsup("cimport unknown keyword " + kn2)
        args = ordered
    if sig.find("?") >= 0:
        # 未建模的签名（回调/按值结构体等）：fail-closed 拒编。
        unsup("cimport unsupported signature " + entry.key)
    toks: list[str] = cabi_sig_tokens(sig)
    if not toks:
        unsup("cimport signature " + entry.key)
    # The first token describes the return value, including aggregate returns.
    nfixed: int = len(toks) - 1
    if entry.varargs == 1:
        if len(args) < nfixed:
            unsup("cimport arity " + entry.key)
    elif len(args) != nfixed:
        unsup("cimport arity " + entry.key)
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
            # 按值传递要求布局一致，指针不能代替结构体值。
            stv: list[int] = cabi_struct_tok(k)
            gs: int = struct_find(m.semantic.c_imports, got)
            if (len(stv) != 2 or gs < 0 or m.semantic.c_imports.layouts[gs].size != stv[0] or
                    cabi_struct_fp_mask(m.semantic.c_imports, gs) != stv[1]):
                unsup("cimport " + entry.key + " argument " + str(i + 1) +
                      ": struct ABI mismatch, got " + got)
            vals.append(v)
            abi += k
            i += 1
            continue
        ck: str = k
        if k[0:1] == "C":
            # C 回调实参：必须是 PyAdamas 函数值，签名按 .cpya 声明校验；
            # codegen 把闭包登记到签名槽，实参换成跳板地址。
            cabi_cb_check(m, k, got, entry.key, i + 1)
            vals.append(v)
            abi += ck
            i += 1
            continue
        if k == "b":
            # ptr/ptr[T] 实参：地址（int）或连续缓冲区（list/bytes/buffer）。
            # 指针形参根据实参类型选择数据地址：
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
                unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected list, got " + got)
            if ck == "y" and got != "bytes":
                unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected bytes, got " + got)
            if ck == "g" and got != "buffer[float]" and got != "buffer[int]":
                unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected buffer, got " + got)
        elif (ck == "f" or ck == "F") and (got == IR_INT or is_fixed_wide_ty(got)):
            v = coerce(m, f, v, got, IR_FLOAT)
        elif ck == "S":
            # Optional[str] 实参：None -> NULL（0），str -> char*。
            if got == IR_NONE:
                v = e_const_int(m, f, 0)
            elif got != IR_STR:
                unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected str, got " + got)
        else:
            if ck == "b":
                # ptr/ptr[T] 形参接受任意 C 指针（ptr[T]/Optional[int]）与整数地址；
                # 在调用边界统一转换为裸地址。
                if (ty_ptr_inner(got) == "" and got != IR_INT and
                        ty_opt_inner(got) != IR_INT and got != IR_NONE):
                    unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected ptr, got " + got)
                if m.policy.dynamic_values and ty_opt_inner(got) == IR_INT:
                    v = e_call_rt(m, f, "pa_dyn_to_optional", IR_INT, [v])
                elif m.policy.dynamic_values and got == IR_NONE:
                    v = e_const_int(m, f, 0)
                else:
                    v = coerce(m, f, v, got, IR_INT)
                got = IR_INT
            want = cabi_type(ck)
            if got != want and (is_fixed_wide_ty(want) or want == "u64"):
                # 定宽形参：实参按宽度/符号截断（char/short/... 的 C ABI）。
                v = coerce(m, f, v, got, want)
                got = want
            if got != want:
                unsup("cimport " + entry.key + " argument " + str(i + 1) + ": expected " + want + ", got " + got)
        vals.append(v)
        abi += ck
        i += 1
    if entry.varargs == 1:
        abi = abi + "V"
    # Keep the ABI prefix on the symbol through optimization and packet transfer.
    ext: Rec = rec_call("call.extern", abi + "_" + entry.value, vals)
    if sig[0] == "v":
        ext.dash = 1
        builder_emit(m, f, ext)
        return e_const_none(m, f)
    if sig[0] == "A":
        result: int = builder_def(m, f, entry.result_struct, ext)
        rc_temp_push(m, f, result)
        return result
    ret_t: str = cabi_ret_ty(entry)
    result: int = builder_def(m, f, ret_t, ext)
    if m.policy.dynamic_values and sig[0] == "P" and ret_t == "int | None":
        return e_call_rt(m, f, "pa_dyn_from_optional", ret_t, [result])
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
    seek: Rec = rec_call("call.extern", "is_pa_c_sym_default", [name])
    if handle >= 0:
        seek = rec_call("call.extern", "iis_pa_c_sym_handle", [handle, name])
    addr: int = builder_def(m, f, IR_INT, seek)
    argv.append(addr)
    result: int = builder_def(m, f, ret, rec_call("call.extern", "Z" + code + "V_" + symbol, argv))
    if ret == IR_STR:
        rc_temp_push_borrowed(m, f, result)
    return result
# ──导入类基类（用户类继承模块类）的布局/方法槽/vtable/super 基础设施 ──
# 外部基类需要保留定义模块的虚方法槽号和符号。
def pymodcls_ms_symbol(mod: str, cls: str, slot: int) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$ms$" + cls + "$" + str(slot)
def pymodcls_vt_symbol(mod: str, cls: str) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$vt$" + cls
def pymodcls_os_symbol(mod: str, cls: str) -> str:
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$os$" + cls
def pymodcls_mro_list(imports_ctx: PyImportContext, pci: int) -> list[int]:
    # 模块类单继承链（叶→根）：parent 在 finalize 后已就绪。
    out: list[int] = []
    cur: int = pci
    while cur >= 0 and cur < len(imports_ctx.layouts):
        out.append(cur)
        cur = pymodcls_base_ci(imports_ctx, cur)
    return out
def pymodcls_all_fields(imports_ctx: PyImportContext, pci: int) -> tuple[list[str], list[str]]:
    # 基类完整字段布局（根→叶；与 field_base 的偏移口径一致）。
    chain: list[int] = pymodcls_mro_list(imports_ctx, pci)
    names: list[str] = []
    tys: list[str] = []
    i: int = len(chain) - 1
    while i >= 0:
        c: int = chain[i]
        j: int = 0
        while j < len(imports_ctx.layouts[c].fields):
            names.append(imports_ctx.layouts[c].fields[j].name)
            tys.append(imports_ctx.layouts[c].fields[j].ty)
            j += 1
        i -= 1
    return (names, tys)
def pymodcls_ext_bases(imports_ctx: PyImportContext, pci: int) -> list[ExtBase]:
    # 每个导入祖先一份运行期镜像（MRO 顺序：叶→根）。
    out: list[ExtBase] = []
    chain: list[int] = pymodcls_mro_list(imports_ctx, pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        out.append(ExtBase(imports_ctx.layouts[c].mod, imports_ctx.layouts[c].name))
        i += 1
    return out
def pymodcls_method_key(imports_ctx: PyImportContext, row: int) -> str:
    return imports_ctx.methods[row].slot_key


def pymodcls_reserve_slots(imports_ctx: PyImportContext, pci: int) -> None:
    # 继承时保持定义模块的槽号。
    for c in pymodcls_mro_list(imports_ctx, pci):
        layout: PyClassLayout = imports_ctx.layouts[c]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            if imports_ctx.methods[k].slot >= 0:
                slot_reserve(imports_ctx, pymodcls_method_key(imports_ctx, k), imports_ctx.methods[k].slot)


def pymodcls_lk_merge(imports_ctx: PyImportContext, ci: Cls) -> None:
    # 导入基类方法进用户类的查找表：lk_owner = -2-pci，lk_own = PM 行号。
    pci: int = ci.modcls_base_ci
    chain: list[int] = pymodcls_mro_list(imports_ctx, pci)
    i: int = 0
    while i < len(chain):
        c: int = chain[i]
        layout: PyClassLayout = imports_ctx.layouts[c]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            method: PyModuleMethod = imports_ctx.methods[k]
            if method.kind in (3, 4, 5) or cls_lk_find(ci, method.name) >= 0:
                continue
            ci.lk_names.append(method.name)
            ci.lk_slots.append(method.slot)
            ci.lk_rets.append(method.signature.ret)
            ci.lk_ptys.append(method.signature.params[:])
            ci.lk_pnames.append(method.signature.names[:])
            ci.lk_own.append(k)
            ci.lk_owner.append(-2 - pci)
            ci.lk_kinds.append(method.kind)
        i += 1
def pymodcls_fill_vtable(imports_ctx: PyImportContext, ci: Cls) -> None:
    # 导入方法槽的外部实现符号（MRO 叶→根，先到先得；本类覆盖稍后清空）。
    for c in pymodcls_mro_list(imports_ctx, ci.modcls_base_ci):
        layout: PyClassLayout = imports_ctx.layouts[c]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            method: PyModuleMethod = imports_ctx.methods[k]
            s: int = method.slot
            if method.kind == 0 and s >= 0 and s < len(ci.vtable_ext) and ci.vtable_ext[s] == "":
                ci.vtable_ext[s] = pymodcls_ms_symbol(layout.mod, layout.name, s)


def pymodcls_method_owner(imports_ctx: PyImportContext, pci: int, name: str) -> int:
    # 方法实现所属的模块类（叶→根，返回 PM 方法行号；-1 = 没有）。
    for c in pymodcls_mro_list(imports_ctx, pci):
        layout: PyClassLayout = imports_ctx.layouts[c]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            method: PyModuleMethod = imports_ctx.methods[k]
            if method.name == name and method.kind in (0, 1, 2):
                return k
    return -1


def pymodcls_class_ref(imports_ctx: PyImportContext, n: Node, pci: int) -> bool:
    # 类接收者判定：from-import 的类名 / mod.Cls（实例接收者不在此列）。
    if pymodcls_expr_class(imports_ctx, n) == pci:
        return True
    if is_name_expr(n):
        r: PySymbolBinding = pymod_from_row(imports_ctx, head_args(n.head))
        if r.kind == 3:
            if pymodcls_of_attr(imports_ctx, r.mod, r.member) == pci:
                return True
        return False
    if is_attribute_expr(n):
        m0: str = pymod_node_module(imports_ctx, n.kids[0])
        if m0 == "":
            return False
        mem: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(imports_ctx, m0, mem) == pci:
            return True
    return False
def pymodcls_class_object(m: IrMod, f: IrFn, pci: int) -> int:
    # 导入类的运行期类对象（ctorm vtable + 限定名）：cls.method() 的 cls 实参。
    mod: str = m.imports.layouts[pci].mod
    nm: str = m.imports.layouts[pci].name
    fty: str = pymodcls_ctor_ty(m.imports, pci)
    gi: int = gadd(m, pymodcls_symbol(mod, nm), fty)
    ctor: int = e_load_global(m, f, gi, fty)
    vt_ref: Rec = rec_simple("class.extaddr")
    vt_ref.operands.symbol = pymodcls_vt_symbol(mod, nm)
    vt: int = builder_def(m, f, IR_INT, vt_ref)
    cid: int = e_const_int(m, f, 0)
    qn: int = e_const_str(m, f, intern_str(m, mod + "." + nm))
    cty: str = "type[" + m.imports.layouts[pci].ty + "]"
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
    # 处理导入类的静态方法和类方法。
    row: int = pymodcls_method_owner(m.imports, ci, attr)
    if row < 0:
        unsup("module class " + m.imports.layouts[ci].name + " has no method " + attr)
    method: PyModuleMethod = m.imports.methods[row]
    kind: int = method.kind
    if kind != 1 and kind != 2:
        unsup("module class " + m.imports.layouts[ci].name + "." + attr + " is not static/class")
    if not pymodcls_class_ref(m.imports, fn0.kids[0], ci):
        # 实例接收者上的 staticmethod/classmethod：实例先求值（副作用与
        # 求值顺序），方法体不吃 self，classmethod 传静态类对应的类对象。
        rt0: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
        rpci: int = pymodcls_by_ty(m.imports, rt0)
        if rpci < 0:
            unsup("module class " + m.imports.layouts[ci].name + "." + attr +
                  " static/class method on non-class receiver")
        gen_expr(m, f, env, fn0.kids[0])
    ret: str = method.signature.ret
    if ret == "":
        unsup("module class " + m.imports.layouts[ci].name + "." + attr +
              " return type not annotated (inference not modeled)")
    diag: str = "module class " + m.imports.layouts[ci].name + "." + attr
    more: list[int] = pymodcls_bind_args(m, f, env, n, method.signature, diag)
    argv: list[int] = []
    if kind == 2:
        argv.append(pymodcls_class_object(m, f, ci))
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    # classmethod 的接收者是访问类，外部实现符号则来自方法定义类。
    owner: PyClassLayout = m.imports.layouts[method.owner]
    sym: str = pymodcls_ms_symbol(owner.mod, owner.name, method.slot)
    abi: str = pymodcls_ext_ret_code(ret)
    i = 0
    while i < len(argv):
        abi += pymodcls_ext_arg_code(fn_vty(f, argv[i]))
        i += 1
    ext: Rec = rec_call("call.extern", abi + "_" + sym, argv)
    if ret == IR_NONE:
        ext.dash = 1
        builder_emit(m, f, ext)
        return e_const_none(m, f)
    res: int = builder_def(m, f, ret, ext)
    rc_method_result(m, f, res, ret)
    return res
